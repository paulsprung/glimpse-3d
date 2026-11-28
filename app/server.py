#!/usr/bin/env python3
"""Glimpse 3D – backend.

Keeps the printer list (data/printers.json), registers each camera stream with
go2rtc and writes the admin login file used by nginx.
Python standard library only.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA_DIR = os.environ.get("DATA_DIR", "/data")
PRINTERS_FILE = os.path.join(DATA_DIR, "printers.json")
GENERATED_PW_FILE = os.path.join(DATA_DIR, "generated_password.txt")
HTPASSWD_FILE = os.environ.get("HTPASSWD_FILE", "/auth/htpasswd")
GO2RTC = os.environ.get("GO2RTC_URL", "http://127.0.0.1:1984").rstrip("/")
LISTEN = os.environ.get("APP_LISTEN", "127.0.0.1")
PORT = int(os.environ.get("APP_PORT", "8081"))
SYNC_INTERVAL = 15

# Printer types: go2rtc source template + port used for online check / detection.
TYPES = {
    "creality_webrtc": {
        "label": "Creality K1 / K2 series",
        "default_name": "Creality K1",
        "src": "webrtc:http://{host}:8000/call/webrtc_local#format=creality",
        "port": 8000,
    },
    "anycubic_flv": {
        "label": "Anycubic Kobra S1 / Kobra 3",
        "default_name": "Anycubic Kobra",
        "src": "http://{host}:18088/flv",
        "port": 18088,
    },
    "klipper_webcam": {
        "label": "Klipper or OctoPrint printer",
        "default_name": "Klipper printer",
        "src": "http://{host}/webcam/?action=stream",
        "port": 80,
    },
    "mjpeg_8080": {
        "label": "Webcam stream on port 8080",
        "default_name": "Printer",
        "src": "http://{host}:8080/?action=stream",
        "port": 8080,
    },
    "elegoo_cc": {
        "label": "Elegoo Centauri Carbon",
        "default_name": "Centauri Carbon",
        "src": "http://{host}:3031/video",
        "port": 3031,
    },
    "bambu_rtsp": {
        "label": "Bambu Lab X1 / H2D",
        "default_name": "Bambu Lab",
        "src": "rtspx://bblp:{code}@{host}:322/streaming/live/1",
        "port": 322,
        "needs_code": True,
    },
    "custom": {
        "label": "Stream address",
        "default_name": "Printer",
        "src": "{url}",
        "port": None,
        "needs_url": True,
    },
}

HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
CODE_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
# Network sources only – no exec:/ffmpeg: sources (those could run commands).
URL_RE = re.compile(r"^(?:webrtc:)?(?:https?|rtsps?|rtspx|rtmp)://[^\s'\"<>]+$")

lock = threading.Lock()
status_cache = {"t": 0.0, "data": {}}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- storage
def load():
    try:
        with open(PRINTERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        log("cannot read printers.json:", e)
        return []


def save(printers):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = PRINTERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(printers, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PRINTERS_FILE)


def source_for(p):
    t = TYPES[p["type"]]
    return t["src"].format(host=p.get("host", ""), code=p.get("code", ""), url=p.get("url", ""))


def check_target(p):
    t = TYPES[p["type"]]
    if t["port"]:
        return p.get("host"), t["port"]
    u = urllib.parse.urlsplit(p.get("url", "").removeprefix("webrtc:"))
    default = {"http": 80, "https": 443, "rtsp": 554, "rtsps": 322, "rtspx": 322, "rtmp": 1935}
    return u.hostname, u.port or default.get(u.scheme)


def public(p):
    out = {k: p[k] for k in ("id", "name", "type", "host", "url") if k in p}
    out["has_code"] = bool(p.get("code"))
    return out


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "printer"
    return f"{s}-{secrets.token_hex(2)}"


def validate(body, existing=None):
    """Validate form data and return a printer record (raises ValueError)."""
    name = str(body.get("name", "")).strip()[:60]
    ptype = body.get("type")
    if not name:
        raise ValueError("Please enter a name.")
    if ptype not in TYPES:
        raise ValueError("Find the camera first, or enter a stream address.")
    t = TYPES[ptype]
    p = {"id": existing["id"] if existing else slug(name), "name": name, "type": ptype}
    if t.get("needs_url"):
        url = str(body.get("url", "")).strip()
        if not URL_RE.match(url):
            raise ValueError("That stream address doesn't look right. It should start with http://, https://, rtsp://, rtsps:// or rtmp://.")
        p["url"] = url
    else:
        host = str(body.get("host", "")).strip()
        if not HOST_RE.match(host):
            raise ValueError("Please enter a valid IP address or hostname.")
        p["host"] = host
    if t.get("needs_code"):
        code = str(body.get("code", "")).strip()
        if not code and existing and existing.get("type") == ptype:
            code = existing.get("code", "")
        if not CODE_RE.match(code):
            raise ValueError("Enter the access code shown on the printer's screen.")
        p["code"] = code
    return p


# ---------------------------------------------------------------- go2rtc
def go2rtc(method, path, **params):
    url = f"{GO2RTC}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=5) as r:
        body = r.read()
    return json.loads(body) if body.strip().startswith(b"{") else None


def push_stream(p):
    try:
        try:
            go2rtc("DELETE", "/api/streams", src=p["id"])
        except urllib.error.HTTPError:
            pass
        go2rtc("PUT", "/api/streams", name=p["id"], src=source_for(p))
        return True
    except Exception as e:  # noqa: BLE001 – go2rtc may not be up yet
        log("go2rtc: could not add stream", p["id"], "-", e)
        return False


def remove_stream(pid):
    try:
        go2rtc("DELETE", "/api/streams", src=pid)
    except Exception as e:  # noqa: BLE001
        log("go2rtc: could not remove stream", pid, "-", e)


def sync_loop():
    """Make sure go2rtc knows every printer (e.g. after a go2rtc restart)."""
    while True:
        try:
            have = go2rtc("GET", "/api/streams") or {}
            for p in load():
                if p["id"] not in have and push_stream(p):
                    log("go2rtc: stream added:", p["id"])
        except Exception as e:  # noqa: BLE001
            log("go2rtc not reachable:", e)
        time.sleep(SYNC_INTERVAL)


# ---------------------------------------------------------------- network checks
def tcp_open(host, port, timeout=1.2):
    if not host or not port:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_peek(url, timeout=2.0):
    """Return (content type, first bytes) or None."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
            return r.headers.get("Content-Type", ""), r.read(64)
    except Exception:  # noqa: BLE001
        return None


def is_image(res):
    return bool(res) and (res[0].startswith("image/") or res[1].startswith(b"\xff\xd8"))


def says_ok(res):
    return bool(res) and res[1].strip().startswith(b"ok")


def detect(host):
    checks = {
        "anycubic_flv": lambda: says_ok(http_peek(f"http://{host}:18088/")),
        "creality_webrtc": lambda: tcp_open(host, 8000),
        "bambu_rtsp": lambda: tcp_open(host, 322),
        "elegoo_cc": lambda: tcp_open(host, 3031),
        "klipper_webcam": lambda: is_image(http_peek(f"http://{host}/webcam/?action=snapshot")),
        "mjpeg_8080": lambda: is_image(http_peek(f"http://{host}:8080/?action=snapshot")),
    }
    with ThreadPoolExecutor(len(checks) + 1) as ex:
        futures = {k: ex.submit(fn) for k, fn in checks.items()}
        reach = ex.submit(lambda: any(tcp_open(host, p, 0.8) for p in (80, 443, 8000, 18088, 322)))
        matches = [k for k, f in futures.items() if f.result()]
        reachable = bool(matches) or reach.result()
    return {"matches": matches, "reachable": reachable}


def online_status(printers):
    now = time.time()
    if now - status_cache["t"] < 10 and set(status_cache["data"]) == {p["id"] for p in printers}:
        return status_cache["data"]
    with ThreadPoolExecutor(max(1, min(16, len(printers)))) as ex:
        res = {p["id"]: ex.submit(tcp_open, *check_target(p)) for p in printers}
        data = {k: f.result() for k, f in res.items()}
    status_cache.update(t=now, data=data)
    return data


# ---------------------------------------------------------------- admin login
def ensure_htpasswd():
    """Write the nginx login file for the single admin account."""
    user = os.environ.get("ADMIN_USER", "admin").strip() or "admin"
    pw = os.environ.get("ADMIN_PASSWORD", "")
    if not pw:
        try:
            with open(GENERATED_PW_FILE, encoding="utf-8") as f:
                pw = f.read().strip()
        except FileNotFoundError:
            pw = secrets.token_urlsafe(12)
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(GENERATED_PW_FILE, "w", encoding="utf-8") as f:
                f.write(pw + "\n")
        log("=" * 56)
        log("No ADMIN_PASSWORD set – generated one for you:")
        log(f"  user: {user}   password: {pw}")
        log("(saved in data/generated_password.txt)")
        log("=" * 56)
    salt = secrets.token_bytes(8)
    digest = hashlib.sha1(pw.encode() + salt).digest()
    os.makedirs(os.path.dirname(HTPASSWD_FILE), exist_ok=True)
    with open(HTPASSWD_FILE, "w", encoding="utf-8") as f:
        f.write(f"{user}:{{SSHA}}{base64.b64encode(digest + salt).decode()}\n")
    os.chmod(HTPASSWD_FILE, 0o644)


# ---------------------------------------------------------------- HTTP API
class Handler(BaseHTTPRequestHandler):
    server_version = "Glimpse3D"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 65536:
            raise ValueError("Request too large.")
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise ValueError("Invalid request.") from None
        if not isinstance(data, dict):
            raise ValueError("Invalid request.")
        return data

    def route(self):
        path = urllib.parse.urlsplit(self.path).path.rstrip("/")
        return path.split("/")[2:] if path.startswith("/app/") else None

    def find(self, printers, pid):
        return next((n for n, p in enumerate(printers) if p["id"] == pid), None)

    def do_GET(self):
        parts = self.route()
        if parts == ["types"]:
            return self.send_json(200, [{"id": k, **{x: v for x, v in t.items() if x != "src"}}
                                        for k, t in TYPES.items()])
        if parts == ["printers"]:
            printers = load()
            status = online_status(printers)
            return self.send_json(200, [{**public(p), "online": status.get(p["id"], False)} for p in printers])
        self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        parts = self.route()
        try:
            body = self.read_json()
            if parts == ["printers"]:
                with lock:
                    printers = load()
                    p = validate(body)
                    printers.append(p)
                    save(printers)
                push_stream(p)
                status_cache["t"] = 0
                log("printer added:", p["id"], p["type"])
                return self.send_json(201, public(p))
            if parts == ["detect"]:
                host = str(body.get("host", "")).strip()
                if not HOST_RE.match(host):
                    raise ValueError("Please enter a valid IP address.")
                return self.send_json(200, detect(host))
            if parts and len(parts) == 3 and parts[0] == "printers" and parts[2] == "move":
                with lock:
                    printers = load()
                    i = self.find(printers, parts[1])
                    if i is None:
                        return self.send_json(404, {"error": "Printer not found"})
                    j = i + (1 if body.get("dir") == 1 else -1)
                    if 0 <= j < len(printers):
                        printers[i], printers[j] = printers[j], printers[i]
                        save(printers)
                return self.send_json(200, {"ok": True})
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        self.send_json(404, {"error": "Not found"})

    def do_PUT(self):
        parts = self.route()
        if not (parts and len(parts) == 2 and parts[0] == "printers"):
            return self.send_json(404, {"error": "Not found"})
        try:
            body = self.read_json()
            with lock:
                printers = load()
                i = self.find(printers, parts[1])
                if i is None:
                    return self.send_json(404, {"error": "Printer not found"})
                p = validate(body, existing=printers[i])
                printers[i] = p
                save(printers)
            push_stream(p)
            status_cache["t"] = 0
            log("printer updated:", p["id"])
            self.send_json(200, public(p))
        except ValueError as e:
            self.send_json(400, {"error": str(e)})

    def do_DELETE(self):
        parts = self.route()
        if not (parts and len(parts) == 2 and parts[0] == "printers"):
            return self.send_json(404, {"error": "Not found"})
        with lock:
            printers = load()
            rest = [p for p in printers if p["id"] != parts[1]]
            if len(rest) == len(printers):
                return self.send_json(404, {"error": "Printer not found"})
            save(rest)
        remove_stream(parts[1])
        status_cache["t"] = 0
        log("printer removed:", parts[1])
        self.send_json(200, {"ok": True})


def main():
    ensure_htpasswd()
    threading.Thread(target=sync_loop, daemon=True).start()
    log(f"backend listening on {LISTEN}:{PORT}, go2rtc: {GO2RTC}")
    ThreadingHTTPServer((LISTEN, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
