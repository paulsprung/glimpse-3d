'use strict';

const $ = (id) => document.getElementById(id);
const grid = $('grid');
const dlg = $('dlg');

let types = {};          // id -> { label, default_name, needs_code, needs_url }
let printers = [];
let editing = null;      // printer being edited, null when adding
let found = null;        // { host, type } from the last successful "Find camera"
let autoName = '';       // name we filled in, so we don't overwrite the user's own

// ------------------------------------------------------------ API
async function api(method, path, body) {
  const res = await fetch('/app/' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'The server answered with error ' + res.status + '.');
  return data;
}

const playerUrl = (id) => '/stream.html?src=' + encodeURIComponent(id) + '&media=video';
const soloUrl = (id) => '?cam=' + encodeURIComponent(id);
const soloId = new URLSearchParams(location.search).get('cam');

// ------------------------------------------------------------ fit to screen
// Pick the column count that gives the biggest tiles while every camera
// still fits on screen (like a video call). Narrow screens: one column.
const GAP = 16;
const BAR = 52;      // card header + borders
const MIN_W = 320;

function layout() {
  const n = printers.length;
  const W = grid.clientWidth - parseFloat(getComputedStyle(grid).paddingLeft) - parseFloat(getComputedStyle(grid).paddingRight);
  const H = window.innerHeight - grid.getBoundingClientRect().top - GAP;
  if (!n || W < 2 * MIN_W) { grid.style.gridTemplateColumns = ''; return; }
  let best = { w: 0, cols: 1 };
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols);
    const byWidth = (W - (cols - 1) * GAP) / cols;
    const byHeight = ((H - (rows - 1) * GAP) / rows - BAR) * 16 / 9;
    const w = Math.min(byWidth, byHeight);
    if (w > best.w) best = { w, cols };
  }
  grid.style.gridTemplateColumns = best.w < MIN_W ? '' : 'repeat(' + best.cols + ', ' + Math.floor(best.w) + 'px)';
}
window.addEventListener('resize', layout);

// ------------------------------------------------------------ cards
function render() {
  $('empty').hidden = printers.length > 0;
  const keep = new Map([...grid.children].map((el) => [el.dataset.id, el]));
  const order = [];
  for (const p of printers) {
    let el = keep.get(p.id);
    const sig = JSON.stringify([p.type, p.host, p.url]);
    if (!el || el.dataset.sig !== sig) {
      if (el) el.remove();
      el = makeCard(p);
      el.dataset.sig = sig;
    }
    keep.delete(p.id);
    updateCard(el, p);
    order.push(el);
  }
  keep.forEach((el) => el.remove());
  order.forEach((el, i) => { if (grid.children[i] !== el) grid.insertBefore(el, grid.children[i] || null); });
  layout();
}

// Single camera on its own page (opened from a card in a new tab)
function renderSolo() {
  const p = printers.find((x) => x.id === soloId);
  const frame = $('soloFrame');
  document.title = p ? p.name + ' – Glimpse' : 'Glimpse';
  if (p && !frame.src) frame.src = playerUrl(p.id);
  $('soloName').textContent = p ? p.name : 'This printer was removed.';
}

function makeCard(p) {
  const el = $('cardTpl').content.firstElementChild.cloneNode(true);
  el.dataset.id = p.id;
  const frame = el.querySelector('iframe');
  frame.src = playerUrl(p.id);
  el.querySelector('[data-a="open"]').href = soloUrl(p.id);
  el.querySelector('[data-a="reload"]').onclick = () => { frame.src = playerUrl(p.id); };
  el.querySelector('[data-a="full"]').onclick = () => {
    const fn = frame.requestFullscreen || frame.webkitRequestFullscreen;
    if (fn) Promise.resolve(fn.call(frame)).catch(() => {});
  };
  el.querySelector('[data-a="edit"]').onclick = () => openDialog(printers.find((x) => x.id === p.id));
  return el;
}

function updateCard(el, p) {
  el.classList.toggle('is-offline', !p.online);
  el.querySelector('.name').textContent = p.name;
  el.querySelector('iframe').title = 'Camera of ' + p.name;
  const dot = el.querySelector('.dot');
  dot.classList.toggle('on', !!p.online);
  dot.title = p.online ? 'Online' : 'Offline';
}

async function refresh() {
  try {
    printers = await api('GET', 'printers');
    if (soloId) renderSolo(); else render();
  } catch (e) {
    console.warn(e);
  }
}

// ------------------------------------------------------------ dialog
function show(id, on) { $(id).hidden = !on; }

function setStatus(text, kind) {
  const s = $('status');
  s.textContent = text;
  s.className = 'status ' + (kind || '');
  s.hidden = !text;
}

function setName(name) {
  const f = $('fName');
  if (!f.value.trim() || f.value === autoName) { f.value = name; autoName = name; }
}

function useType(typeId) {
  const t = types[typeId] || {};
  found = { host: $('fHost').value.trim(), type: typeId };
  show('codeField', !!t.needs_code);
  show('urlField', !!t.needs_url);
  setName(t.default_name || 'Printer');
}

function resetFound() {
  found = null;
  setStatus('');
  show('matchField', false);
  show('codeField', false);
  show('urlField', false);
  if (!editing) show('nameField', false);
}

function openDialog(p) {
  editing = p || null;
  found = null;
  autoName = '';
  $('form').reset();
  $('formError').textContent = '';
  setStatus('');
  show('matchField', false);
  show('editActions', !!p);
  const del = $('deleteBtn');
  del.textContent = 'Remove';
  del.classList.remove('armed');

  if (!p) {
    $('dlgTitle').textContent = 'Add printer';
    $('saveBtn').textContent = 'Save';
    show('hostField', true);
    show('urlField', false);
    show('codeField', false);
    show('nameField', false);
  } else {
    const t = types[p.type] || {};
    $('dlgTitle').textContent = 'Edit printer';
    $('saveBtn').textContent = 'Save';
    $('fName').value = p.name;
    $('fHost').value = p.host || '';
    $('fUrl').value = p.url || '';
    $('fCode').placeholder = p.has_code ? 'Unchanged' : '';
    show('nameField', true);
    show('hostField', !t.needs_url);
    show('urlField', !!t.needs_url);
    show('codeField', !!t.needs_code);
    found = { host: p.host || '', type: p.type };
  }
  dlg.showModal();
  (p ? $('fName') : $('fHost')).focus();
}

async function find() {
  const host = $('fHost').value.trim();
  if (!host) {
    setStatus('Enter an IP address.', 'missing');
    $('fHost').focus();
    return false;
  }
  const btn = $('findBtn');
  btn.disabled = true;
  $('formError').textContent = '';
  setStatus('Searching …', 'busy');
  try {
    const r = await api('POST', 'detect', { host });
    show('nameField', true);
    if (r.matches.length) {
      useType(r.matches[0]);
      if (r.matches.length > 1) {
        $('matchList').replaceChildren(...r.matches.map((id, i) => {
          const label = document.createElement('label');
          const input = document.createElement('input');
          input.type = 'radio';
          input.name = 'match';
          input.value = id;
          input.checked = i === 0;
          input.onchange = () => useType(id);
          label.append(input, types[id].label);
          return label;
        }));
        show('matchField', true);
        setStatus('', '');
      } else {
        show('matchField', false);
        setStatus('Found ' + types[r.matches[0]].label + '.', 'found');
      }
      $(types[found.type].needs_code ? 'fCode' : 'fName').focus();
      return true;
    }
    // Nothing we recognise: ask for the stream address instead.
    show('matchField', false);
    useType('custom');
    if (!$('fUrl').value.trim()) $('fUrl').value = 'http://' + host + '/';
    setStatus(r.reachable ? 'Camera not recognized.' : 'No answer from ' + host + '.', 'missing');
    $('fUrl').focus();
    return false;
  } catch (e) {
    setStatus(e.message, 'missing');
    return false;
  } finally {
    btn.disabled = false;
  }
}

async function save(ev) {
  ev.preventDefault();
  const host = $('fHost').value.trim();
  const isCustom = found && found.type === 'custom';

  // Not looked up yet, or the IP changed: find the camera first.
  if (!isCustom && (!found || found.host !== host)) {
    const ok = await find();
    if (!ok) return;
  }
  const body = {
    name: $('fName').value.trim(),
    type: found.type,
    host,
    url: $('fUrl').value.trim(),
    code: $('fCode').value.trim(),
  };
  const btn = $('saveBtn');
  btn.disabled = true;
  $('formError').textContent = '';
  try {
    if (editing) await api('PUT', 'printers/' + encodeURIComponent(editing.id), body);
    else await api('POST', 'printers', body);
    dlg.close();
    await refresh();
  } catch (e) {
    $('formError').textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

// Two steps, so a stray click can't remove a printer.
async function remove() {
  if (!editing) return;
  const btn = $('deleteBtn');
  if (!btn.classList.contains('armed')) {
    btn.classList.add('armed');
    btn.textContent = 'Click again to remove';
    return;
  }
  try {
    await api('DELETE', 'printers/' + encodeURIComponent(editing.id));
    dlg.close();
    await refresh();
  } catch (e) {
    $('formError').textContent = e.message;
  }
}

async function move(dir) {
  if (!editing) return;
  try {
    await api('POST', 'printers/' + encodeURIComponent(editing.id) + '/move', { dir });
    await refresh();
  } catch (e) {
    $('formError').textContent = e.message;
  }
}

// ------------------------------------------------------------ start
async function init() {
  if (soloId) document.body.classList.add('is-solo');
  try {
    const list = await api('GET', 'types');
    types = Object.fromEntries(list.map((t) => [t.id, t]));
  } catch (e) {
    $('empty').hidden = false;
    $('empty').querySelector('h2').textContent = "Can't reach the server";
    return;
  }
  $('addBtn').onclick = () => openDialog();
  $('emptyAddBtn').onclick = () => openDialog();
  $('findBtn').onclick = find;
  $('fHost').addEventListener('input', () => {
    if (found && found.type !== 'custom' && found.host !== $('fHost').value.trim()) resetFound();
  });
  $('fHost').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !found) { e.preventDefault(); find(); }
  });
  $('form').onsubmit = save;
  $('cancelBtn').onclick = () => dlg.close();
  $('deleteBtn').onclick = remove;
  $('moveLeft').onclick = () => move(-1);
  $('moveRight').onclick = () => move(1);

  await refresh();
  setInterval(refresh, 30000);
}

const clock = $('clock');
const tick = () => { clock.textContent = new Date().toLocaleTimeString(); };
tick();
setInterval(tick, 1000);
init();
