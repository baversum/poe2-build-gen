#!/usr/bin/env python3
"""Benchmark the headless_eval.lua --daemon mode: one PoB2 process, N evals.

Usage: python3 tools/bench_daemon.py [build.xml] [n_evals]
Prints per-eval CPU seconds (from __eval_cpu_s) and wall time per eval.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def main() -> int:
    xml_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/build.xml"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    pob2 = os.environ.get("POB2_DIR", "/tmp/pob2")
    luajit = os.environ.get("LUAJIT_BIN", "luajit")
    cpath = os.environ.get("POB2_CPATH", "")

    with open(xml_path, "rb") as f:
        xml = f.read()

    env = dict(os.environ)
    env["LUA_PATH"] = f"{pob2}/runtime/lua/?.lua;{pob2}/runtime/lua/?/init.lua;;"
    if cpath:
        env["LUA_CPATH"] = f"{cpath}/?.so;;"

    proc = subprocess.Popen(
        [luajit, os.path.join(HERE, "headless_eval.lua"), "--daemon"],
        cwd=os.path.join(pob2, "src"),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    block = str(len(xml)).encode() + b"\n" + xml + b"\n"
    cpu_times = []
    wall_times = []
    for i in range(n):
        t0 = time.perf_counter()
        proc.stdin.write(block)
        proc.stdin.flush()
        line = proc.stdout.readline()
        t1 = time.perf_counter()
        if not line:
            print(f"daemon died at eval {i}", file=sys.stderr)
            break
        stats = json.loads(line)
        cpu_times.append(stats.pop("__eval_cpu_s", None))
        wall_times.append(t1 - t0)
        if i == 0:
            print(f"eval 0: TotalDPS={stats.get('TotalDPS'):.0f} Life={stats.get('Life')} "
                  f"keys={len(stats)}")
    proc.stdin.close()
    proc.wait(timeout=30)

    print(f"\n{n} evals in one process:")
    if cpu_times:
        print(f"  cpu s/eval: first={cpu_times[0]:.3f} min={min(cpu_times):.3f} "
              f"avg={sum(cpu_times)/len(cpu_times):.3f}")
    if wall_times:
        print(f"  wall s/eval: first={wall_times[0]:.3f} min={min(wall_times):.3f} "
              f"avg={sum(wall_times)/len(wall_times):.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
