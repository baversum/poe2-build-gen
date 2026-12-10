#!/usr/bin/env python3
"""eval_build.py — M1 headless evaluator: PoB2 build in -> stats JSON out.

Accepts a pobb.in URL, a raw export code, an encoded .code file, or a decoded
build XML, runs PoB2 headless (one-shot process) and prints the stats as JSON.

Env:
  RUNTIME_DIR  (default /tmp/poe2-build-gen-runtime)  from setup_runtime.sh
  POB2_DIR     PoB2 checkout   (default $RUNTIME_DIR/pob2)
  LUAJIT_BIN   luajit binary   (default $RUNTIME_DIR/luajit/bin/luajit)
  CLIBS_DIR    dir with lua-utf8.so (default $RUNTIME_DIR/clibs)

Usage:
  python3 tools/eval_build.py https://pobb.in/XXXX/raw
  python3 tools/eval_build.py build.xml
  python3 tools/eval_build.py --key TotalDPS,Life build.code
"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decode_pob import decode  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME_DIR = os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime")
POB2_DIR = os.environ.get("POB2_DIR", os.path.join(RUNTIME_DIR, "pob2"))
LUAJIT_BIN = os.environ.get("LUAJIT_BIN", os.path.join(RUNTIME_DIR, "luajit", "bin", "luajit"))
CLIBS_DIR = os.environ.get("CLIBS_DIR", os.path.join(RUNTIME_DIR, "clibs"))


def load_xml(src: str) -> bytes:
    if src.startswith("http://") or src.startswith("https://"):
        import urllib.request
        with urllib.request.urlopen(src) as r:
            code = r.read().decode()
        return decode(code)
    with open(src, "rb") as f:
        data = f.read()
    if data.lstrip()[:5] == b"<?xml" or data.lstrip()[:15] == b"<PathOfBuilding2":
        return data
    return decode(data.decode())


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keys = None
    for a in sys.argv[1:]:
        if a.startswith("--key="):
            keys = a[len("--key="):].split(",")
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    src = args[0]

    xml = load_xml(src)
    env = dict(os.environ)
    env["LUA_PATH"] = f"{POB2_DIR}/runtime/lua/?.lua;{POB2_DIR}/runtime/lua/?/init.lua;;"
    env["LUA_CPATH"] = f"{CLIBS_DIR}/?.so;;"

    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as tf:
        tf.write(xml)
        xml_path = tf.name
    try:
        # arg[1] is consumed by PoB2 Main.lua as a possible import link -> dummy "x".
        proc = subprocess.run(
            [LUAJIT_BIN, os.path.join(HERE, "headless_eval.lua"), "x", xml_path],
            cwd=os.path.join(POB2_DIR, "src"),
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
    finally:
        os.unlink(xml_path)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    stats = json.loads(proc.stdout.strip().splitlines()[-1])
    if keys:
        stats = {k: stats.get(k) for k in keys}
    print(json.dumps(stats, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
