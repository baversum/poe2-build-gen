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
RUNNING = {"active": False, "log": ""}

INDEX = """<!doctype html><html><head><meta charset="utf-8"><title>poe2-build-gen</title>
<style>
body { font-family: system-ui, sans-serif; background:#14161c; color:#d7dae0; max-width:760px; margin:30px auto; }
h1 { color:#e8b34b; } label { display:block; margin-top:10px; font-size:13px; color:#9ab; }
select, input[type=number] { width:100%; padding:7px; background:#1c1f27; color:#d7dae0; border:1px solid #2c303c; border-radius:5px; }
.row { display:flex; gap:10px; } .row > div { flex:1; }
button { margin-top:16px; padding:10px 22px; background:#e8b34b; border:0; border-radius:6px; font-weight:bold; cursor:pointer; }
.hint { font-size:12px; color:#889; }
</style></head><body>
<h1>poe2-build-gen — build finder</h1>
<form id="f">
  <label>Mode</label>
  <select name="mode" id="mode">
    <option value="class">I pick a CLASS → best builds for it</option>
    <option value="skill">I pick a SKILL → classes/ascendancies that make it viable</option>
    <option value="unique">I pick a UNIQUE → builds built around it</option>
  </select>
  <div class="row">
    <div><label>Class (mode class, or to restrict)</label><select name="cls" id="cls"></select></div>
    <div><label>Ascendancy</label><select name="ascend" id="ascend">
      <option value="auto">auto — test all, keep best</option>
      <option value="">none</option></select></div>
    <div><label>Element</label><select name="element" id="element">
      <option value="">(any)</option><option>fire</option><option>cold</option>
      <option>lightning</option><option>chaos</option><option>physical</option></select></div>
  </div>
  <div class="row">
    <div><label>Skill (mode skill)</label><select name="skill" id="skill"></select></div>
    <div><label>Unique (mode unique)</label><select name="unique" id="unique"></select></div>
  </div>
  <div class="row">
    <div><label>Level</label><input type="number" name="level" value="90"></div>
    <div><label>Boss config</label><select name="boss">
      <option value="">(none)</option><option>Boss</option><option>Pinnacle</option><option>Uber</option></select></div>
    <div><label>Top N</label><input type="number" name="top" value="3"></div>
  </div>
  <label><input type="checkbox" name="craft" checked> craft gear from real mod pool + craft plan (M4)</label>
  <label><input type="checkbox" name="variants" checked> budget variants (budget,mid as ItemSets + costs)</label>
  <label><input type="checkbox" name="with_ascend"> test all ascendancies</label>
  <div class="row">
    <div><label>Workers (parallel PoB2)</label><input type="number" name="workers" value="4"></div>
    <div><label>Tree climb iters</label><input type="number" name="iters" value="3"></div>
  </div>
  <button type="submit">Generate builds</button>
  <p class="hint" id="status"></p>
</form>
<script>
const $ = id => document.getElementById(id);
function loadAsc() {
  fetch('/api/options?class=' + encodeURIComponent($('cls').value)).then(r => r.json()).then(o => {
    $('ascend').length = 2;
    for (const a of (o.ascendancies || []))
      $('ascend').add(new Option(a.name + '  (' + a.internalId + ')', a.internalId));
  });
}
fetch('/api/options').then(r => r.json()).then(o => {
  for (const c of o.classes) $('cls').add(new Option(c, c));
  for (const s of o.skills) $('skill').add(new Option(s, s));
  for (const u of o.uniques) $('unique').add(new Option(u, u));
  loadAsc();
});
$('cls').onchange = loadAsc;
$('f').onsubmit = e => {
  e.preventDefault();
  $('status').textContent = 'generating… (can take 1-3 min)';
  const fd = new FormData($('f'));
  fetch('/api/run', {method: 'POST', body: fd}).then(r => r.json()).then(j => {
    if (j.ok) { $('status').textContent = 'done → opening report'; location.href = '/report'; }
    else $('status').textContent = 'error: ' + j.log;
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
    if cls and cls in d["classes"]:
        out["ascendancies"] = [{"internalId": a.get("internalId"), "name": a.get("name")}
                               for a in d["classes"][cls]["ascendancies"] if a.get("internalId")]
    return out


def run_finder(params):
    mode = params.get("mode", ["class"])[0]
    cmd = [sys.executable, os.path.join(HERE, "build_finder.py"),
           "--mode", mode, "--level", params.get("level", ["90"])[0],
           "--top", params.get("top", ["3"])[0],
           "--workers", params.get("workers", ["4"])[0],
           "--iters", params.get("iters", ["3"])[0],
           "--data", DATA]
    if params.get("cls"):
        if mode == "skill":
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
    elif params.get("with_ascend"):
        cmd.append("--with-ascend")
    env = dict(os.environ)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
    with open(LAST_JSON, "w") as f:
        f.write(proc.stdout)
    r = subprocess.run([sys.executable, os.path.join(HERE, "report.py"), LAST_JSON, LAST_HTML],
                       capture_output=True, text=True)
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
                self._send(200, open(LAST_HTML, "rb").read())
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
