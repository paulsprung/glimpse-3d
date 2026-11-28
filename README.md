<img src="logo.svg" width="72" alt="">

# Glimpse 3D

All your 3D printer cameras in one web page – self-hosted with Docker, no cloud,
no root/firmware mods on the printers.

- **Add printers by IP**: the hub recognises the printer and its camera on its own. Only unknown cameras need a stream address.
- **Many brands**: Creality K1/K1C/K2, Anycubic Kobra S1/3, Klipper (Mainsail/Fluidd),
  OctoPrint, Bambu Lab X1/H2D, Elegoo Centauri Carbon, Flashforge AD5M, or any custom stream URL.
- **One admin login**, online/offline indicator, fullscreen, reorder, mobile friendly, dark mode.
- Built on [go2rtc](https://github.com/AlexxIT/go2rtc) for the video streams.

## Install

Requirements: a Linux machine / VM / LXC with Docker (the installer can install Docker for you)
on the same network as your printers.

```bash
git clone https://github.com/<you>/glimpse-3d.git
cd glimpse-3d
bash install.sh
```

The installer asks for the port and an admin password, starts everything and
shows you the URL. Open it, click **Add printer**, enter the IP, done.

Manual alternative:

```bash
cp .env.example .env   # set ADMIN_PASSWORD
docker compose up -d
```

## Update

```bash
cd glimpse-3d
bash update.sh
```

Your printers (`data/`) and settings (`.env`) are kept.

## Supported printers

| Type | Stream used | Notes |
|---|---|---|
| Creality K1 / K1C / K1 Max / K2 (new firmware) | WebRTC on port 8000 | no root needed |
| Creality K1 (older firmware), Flashforge AD5M | MJPEG `:8080/?action=stream` | |
| Anycubic Kobra S1 / Kobra 3 | HTTP-FLV `:18088/flv` | camera may only run while the Anycubic app requests it |
| Klipper (Mainsail / Fluidd), OctoPrint | MJPEG `/webcam/?action=stream` | |
| Bambu Lab X1 / X1C / H2D | RTSPS `:322` | enable **LAN live view**, needs the access code |
| Elegoo Centauri Carbon | MJPEG `:3031/video` | |
| Anything else | custom URL | `http(s)://`, `rtsp(s)://`, `rtspx://`, `rtmp://`, `webrtc:` |

Bambu Lab P1/A1 use a proprietary camera protocol and are not supported directly.
Stream addresses for most brands come from community reports – PRs for more printers welcome.

## How it works

| Container | Job |
|---|---|
| `go2rtc` | pulls the camera streams and delivers them to the browser (WebRTC / MSE) |
| `app` | small Python backend: printer list, auto-detection, keeps go2rtc in sync |
| `web` | nginx: serves the UI, admin login, proxies to go2rtc and the backend |

All containers use host networking (needed for WebRTC). Ports: `WEB_PORT` (default 8080)
for the UI, 8555 TCP/UDP for WebRTC. go2rtc's own API is only reachable locally.

## Remote access

Use a VPN such as Tailscale or WireGuard – don't forward the port on your router.
If WebRTC doesn't connect remotely, add the VPN address of the host to
`go2rtc/go2rtc.yaml` under `webrtc.candidates`; otherwise the player falls back to MSE.

**Proxmox LXC tip:** if the hub isn't reachable through a Tailscale subnet router running
on the Proxmox host, untick **Firewall** on the container's network device (net0).

## Troubleshooting

```bash
docker compose logs -f          # all logs
docker compose logs app         # generated password, printer changes
```

- **Black video**: close the vendor app/slicer (some printers allow one viewer only) and reload.
- **Forgot the password**: edit `ADMIN_PASSWORD` in `.env`, then `docker compose up -d`.
