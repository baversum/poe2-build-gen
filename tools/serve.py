#!/usr/bin/env python3
"""serve.py — local web UI for build_finder.

  python3 tools/serve.py [--port 8765]
  → open http://localhost:8765 in Firefox

Pick mode/class/skill/unique + options, hit "Generate", get the HTML report
(with hover tooltips) rendered from a fresh build_finder run.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pobgen  # noqa: E402

DATA = os.environ.get("POB2_DATA") or os.path.join(
    os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime"), "data")
LAST_JSON = "/tmp/poe2-build-gen-last.json"
LAST_HTML = "/tmp/poe2-build-gen-last.html"
LAST_META = "/tmp/poe2-build-gen-last-meta.json"
RUNNING = {"active": False, "log": ""}

INDEX = """<!doctype html><html><head><meta charset="utf-8"><title>poe2-build-gen</title>
<style>
body { font-family: system-ui, sans-serif; background:#14161c; color:#d7dae0; max-width:780px; margin:30px auto; padding:0 12px; }
h1 { color:#e8b34b; } label { display:block; margin-top:12px; font-size:13px; color:#9ab; }
select, input[type=number], input[type=text] { width:100%; padding:7px; background:#1c1f27; color:#d7dae0; border:1px solid #2c303c; border-radius:5px; box-sizing:border-box; }
.row { display:flex; gap:10px; } .row > div { flex:1; }
button { margin-top:18px; padding:10px 22px; background:#e8b34b; border:0; border-radius:6px; font-weight:bold; cursor:pointer; }
button:disabled { background:#555; cursor:wait; }
.hint { font-size:12px; color:#889; }
details { margin-top:12px; border:1px solid #2c303c; border-radius:6px; padding:8px; }
summary { cursor:pointer; color:#7fb4e8; }
.chk { display:flex; gap:8px; align-items:center; margin-top:10px; font-size:13px; }
.chk input { width:auto; }
</style></head><body>
<h1>poe2-build-gen — trouve ton build PoE2</h1>
<form id="f">
  <label>Je veux…</label>
  <select name="mode" id="mode">
    <option value="class">Choisir une CLASSE → les meilleurs builds pour cette classe</option>
    <option value="skill">Choisir une SKILL → quelles classes/ascendances la rendent viable</option>
    <option value="unique">Choisir un UNIQUE → des builds construits autour</option>
    <option value="guide">GUIDE CURATÉ → un build réel importé et mesuré (PoB)</option>
  </select>
  <div class="row">
    <div id="w-cls"><label>Classe</label><select name="cls" id="cls"></select></div>
    <div id="w-asc"><label>Ascendance</label><select name="ascend" id="ascend">
      <option value="auto">auto — tester toutes, garder la meilleure</option>
      <option value="">aucune</option></select></div>
  </div>
  <div class="row">
    <div><label>Élément</label><select name="element" id="element">
      <option value="">(peu importe)</option><option>fire</option><option>cold</option>
      <option>lightning</option><option>chaos</option><option>physical</option></select></div>
    <div id="w-skill" style="display:none"><label>Skill</label>
      <input type="text" id="skill-search" placeholder="rechercher…" oninput="filterList('skill')">
      <select name="skill" id="skill" size="4"></select></div>
    <div id="w-unique" style="display:none"><label>Unique</label>
      <input type="text" id="unique-search" placeholder="rechercher…" oninput="filterList('unique')">
      <select name="unique" id="unique" size="4"></select></div>
    <div id="w-guide" style="display:none"><label>Guide</label>
      <select name="guide" id="guide" size="4"></select></div>
  </div>
  <div class="row">
    <div><label>Boss visé</label><select name="boss">
      <option value="">(zone normale)</option><option>Boss</option><option>Pinnacle</option><option>Uber</option></select></div>
    <div><label>Nb de builds</label><input type="number" name="top" value="3" min="1" max="20"></div>
  </div>
  <div class="chk"><input type="checkbox" name="craft" id="craft" checked>
    <label for="craft" style="margin:0">Plan de craft détaillé par emplacement (mods réels, essences, coûts)</label></div>
  <div class="chk"><input type="checkbox" name="variants" id="variants" checked>
    <label for="variants" style="margin:0">Variantes de budget (débutant / milieu de jeu) avec coûts</label></div>
  <details><summary>Options avancées</summary>
    <label>Niveau cible de l'évaluation (le leveling est déjà couvert par la roadmap Act 1 → Endgame)</label>
    <input type="number" name="level" value="90" min="1" max="100">
    <div class="row">
      <div><label>Workers parallèles (PoB2)</label><input type="number" name="workers" value="4" min="1" max="16"></div>
      <div><label>Itérations d'optimisation de l'arbre</label><input type="number" name="iters" value="3" min="0" max="20"></div>
    </div>
  </details>
  <button type="submit" id="go">🔨 Générer les builds</button>
  <button type="button" id="rerun" style="background:#2c303c;color:#d7dae0">↻ Relancer le dernier run</button>
  <p class="hint" id="status"></p>
</form>
<script>
const $ = id => document.getElementById(id);
function filterList(which) {
  const q = $(which + '-search').value.toLowerCase();
  const sel = $(which);
  for (const o of sel.options) o.style.display = o.text.toLowerCase().includes(q) ? '' : 'none';
}
function loadAsc() {
  fetch('/api/options?class=' + encodeURIComponent($('cls').value)).then(r => r.json()).then(o => {
    const cur = $('ascend').value;
    $('ascend').length = 2;
    for (const a of (o.ascendancies || []))
      $('ascend').add(new Option(a.name, a.internalId));
    if (cur) $('ascend').value = cur;
  });
}
fetch('/api/options').then(r => r.json()).then(o => {
  for (const c of o.classes) $('cls').add(new Option(c, c));
  for (const sk of o.skills) $('skill').add(new Option(sk, sk));
  for (const u of o.uniques) $('unique').add(new Option(u, u));
  for (const gd of (o.guides || [])) $('guide').add(new Option(gd.title, gd.id));
  loadAsc();
  const saved = JSON.parse(localStorage.getItem('lastParams') || 'null');
  if (saved) for (const k in saved) { const el = $('f').elements[k]; if (el) el.value = saved[k]; }
});
$('cls').onchange = () => { loadAsc(); $('ascend').value = 'auto'; };
$('mode').onchange = () => {
  const m = $('mode').value;
  $('w-skill').style.display = m === 'skill' ? '' : 'none';
  $('w-unique').style.display = m === 'unique' ? '' : 'none';
  $('w-guide').style.display = m === 'guide' ? '' : 'none';
};
$('mode').onchange();
$('rerun').onclick = () => {
  const saved = localStorage.getItem('lastParams');
  if (saved) { $('f').onsubmit({preventDefault(){}}); }
};
$('f').onsubmit = e => {
  e.preventDefault();
  const btn = $('go'); btn.disabled = true;
  const t0 = Date.now();
  const params = {};
  new FormData($('f')).forEach((v, k) => params[k] = v);
  localStorage.setItem('lastParams', JSON.stringify(params));
  $('status').textContent = 'Génération en cours…';
  fetch('/api/run', {method: 'POST', body: new FormData($('f'))}).then(r => r.json()).then(async j => {
    if (!j.ok) { $('status').textContent = '❌ ' + (j.log || 'déjà en cours'); btn.disabled = false; return; }
    for (;;) {
      await new Promise(r => setTimeout(r, 2000));
      const st = await (await fetch('/api/status')).json();
      if (st.active) {
        $('status').textContent = `Génération en cours… ${((Date.now()-t0)/1000).toFixed(0)} s`;
      } else {
        btn.disabled = false;
        if (st.ok === false) { $('status').textContent = '❌ erreur : ' + (st.log || '').slice(-300); return; }
        $('status').textContent = 'terminé → rapport ouvert';
        location.href = '/report?ts=' + Date.now();
        break;
      }
    }
  });
};
</script></body></html>"""

WAIT = """<!doctype html><head><meta charset="utf-8"><meta http-equiv="refresh" content="15;/report">
<title>generating…</title></head><body style="background:#14161c;color:#d7dae0;font-family:sans-serif">
<p>Build generation running… this page refreshes to the report automatically.</p></body></html>"""


def options_json(cls=None):
    pobgen.DATA_DIR = DATA
    d = pobgen.load_data(DATA)
    skills = sorted({g["name"] for g in d["gems"]
                     if not g.get("isSupport") and isinstance(g.get("tags"), dict)
                     and g["tags"].get("grants_active_skill")})
    uniques = sorted(d["uniques_by_name"].keys())
    out = {"classes": sorted(d["classes"].keys()), "skills": skills, "uniques": uniques}
    gpath = os.path.join(REPO, "data", "guides.json")
    if os.path.exists(gpath):
        out["guides"] = [{"id": gid, "title": gg.get("title", gid)}
                         for gid, gg in json.load(open(gpath)).get("guides", {}).items()]
    if cls and cls in d["classes"]:
        out["ascendancies"] = [{"internalId": a.get("internalId"), "name": a.get("name")}
                               for a in d["classes"][cls]["ascendancies"] if a.get("internalId")]
    return out


def run_finder(params):
    mode = params.get("mode", ["class"])[0]
    if mode == "guide":
        gid = params.get("guide", [""])[0]
        if not gid:
            return False, "no guide selected"
        cmd = [sys.executable, os.path.join(HERE, "guides.py"), "run", gid,
               "--workers", params.get("workers", ["4"])[0]]
        import time as _t
        t0 = _t.time()
        env = dict(os.environ)
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
        with open(LAST_JSON, "w") as f:
            f.write(proc.stdout)
        meta = {"mode": "guide", "guide": gid, "date": _t.strftime("%Y-%m-%d %H:%M"),
                "durée_s": int(_t.time() - t0)}
        with open(LAST_META, "w") as f:
            json.dump(meta, f)
        r = subprocess.run([sys.executable, os.path.join(HERE, "report.py"), LAST_JSON, LAST_HTML,
                            "--meta", LAST_META], capture_output=True, text=True)
        return proc.returncode == 0 and os.path.exists(LAST_HTML), (proc.stderr or r.stderr)[-2000:]
    cmd = [sys.executable, os.path.join(HERE, "build_finder.py"),
           "--mode", mode, "--level", params.get("level", ["90"])[0],
           "--top", params.get("top", ["3"])[0],
           "--workers", params.get("workers", ["4"])[0],
           "--iters", params.get("iters", ["3"])[0],
           "--data", DATA]
    if params.get("cls"):
        if mode in ("skill", "unique"):
            cmd += ["--classes", params["cls"][0]]
        else:
            cmd += ["--class", params["cls"][0]]
    if params.get("element"):
        cmd += ["--element", params["element"][0]]
    if params.get("skill"):
        cmd += ["--skill", params["skill"][0]]
    if params.get("unique"):
        cmd += ["--unique", params["unique"][0]]
    if params.get("boss"):
        cmd += ["--boss", params["boss"][0]]
    if params.get("craft"):
        cmd.append("--craft")
    if params.get("variants"):
        cmd += ["--variants", "budget,mid"]
    asc = params.get("ascend", ["auto"])[0]
    if asc and asc != "auto" and asc != "":
        cmd += ["--ascend", asc]
    else:
        cmd.append("--with-ascend")  # auto: pick the best ascendancy per build
    import time as _t
    t0 = _t.time()
    env = dict(os.environ)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
    with open(LAST_JSON, "w") as f:
        f.write(proc.stdout)
    meta = {k: params.get(k, [""])[0] for k in
            ("mode", "cls", "ascend", "element", "skill", "unique", "level", "boss", "top")}
    meta["date"] = _t.strftime("%Y-%m-%d %H:%M")
    meta["durée_s"] = int(_t.time() - t0)
    with open(LAST_META, "w") as f:
        json.dump(meta, f)
    r = subprocess.run([sys.executable, os.path.join(HERE, "report.py"), LAST_JSON, LAST_HTML,
                        "--meta", LAST_META], capture_output=True, text=True)
    return proc.returncode == 0 and os.path.exists(LAST_HTML), (proc.stderr or r.stderr)[-2000:]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            self._send(200, INDEX.encode())
        elif path == "/api/options":
            q = parse_qs(urlparse(self.path).query)
            self._send(200, json.dumps(options_json(q.get("class", [None])[0])).encode(),
                       "application/json")
        elif path == "/api/status":
            self._send(200, json.dumps(RUNNING).encode(), "application/json")
        elif path == "/report":
            if os.path.exists(LAST_HTML):
                body = open(LAST_HTML, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            else:
                self._send(200, b"<p>No report yet - generate builds first.</p>")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if urlparse(self.path).path != "/api/run":
            self._send(404, b"nf", "text/plain")
            return
        n = int(self.headers.get("Content-Length", 0))
        params = parse_qs(self.rfile.read(n).decode())
        if RUNNING["active"]:
            self._send(200, json.dumps({"ok": False, "log": "already running"}).encode(),
                       "application/json")
            return

        def work():
            RUNNING["active"] = True
            try:
                ok, log = run_finder(params)
                RUNNING["log"] = log
                RUNNING["ok"] = ok
            finally:
                RUNNING["active"] = False
        threading.Thread(target=work, daemon=True).start()
        self._send(200, json.dumps({"ok": True}).encode(), "application/json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    print(f"poe2-build-gen UI → http://localhost:{args.port}  (Ctrl+C to stop)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
