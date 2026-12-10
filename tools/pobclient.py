#!/usr/bin/env python3
"""pobclient.py — persistent client for headless_eval.lua --daemon.

PobDaemon: one PoB2 process, many evals (sequential).
PobPool:    N PoB2 processes (one per thread), evals dispatched in parallel.

    from pobclient import PobDaemon, PobPool
    with PobDaemon() as pob:
        stats = pob.eval_xml(xml_string)        # -> dict of stats
    with PobPool(workers=4) as pool:
        stats = pool.eval_xml(xml_string)
        many = pool.map_eval([xml1, xml2, ...]) # parallel
"""
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME_DIR = os.environ.get("RUNTIME_DIR", "/tmp/poe2-build-gen-runtime")
POB2_DIR = os.environ.get("POB2_DIR", os.path.join(RUNTIME_DIR, "pob2"))
LUAJIT_BIN = os.environ.get("LUAJIT_BIN", os.path.join(RUNTIME_DIR, "luajit", "bin", "luajit"))
CLIBS_DIR = os.environ.get("CLIBS_DIR", os.path.join(RUNTIME_DIR, "clibs"))


class PobDaemon:
    def __init__(self, pob2_dir=POB2_DIR, luajit=LUAJIT_BIN, clibs=CLIBS_DIR):
        env = dict(os.environ)
        env["LUA_PATH"] = f"{pob2_dir}/runtime/lua/?.lua;{pob2_dir}/runtime/lua/?/init.lua;;"
        env["LUA_CPATH"] = f"{clibs}/?.so;;"
        self.proc = subprocess.Popen(
            [luajit, os.path.join(HERE, "headless_eval.lua"), "--daemon"],
            cwd=os.path.join(pob2_dir, "src"),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def eval_xml(self, xml: str) -> dict:
        data = xml.encode("utf-8")
        self.proc.stdin.write(str(len(data)).encode() + b"\n" + data + b"\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("daemon died")
        return json.loads(line)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)
        except Exception:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PobPool:
    """Pool of N persistent PoB2 daemons; one daemon per worker thread.

    Each daemon uses ~400 MB RAM, so keep workers reasonable (4-8 typical).
    """

    def __init__(self, workers: int = 4, **daemon_kwargs):
        self.workers = workers
        self._kw = daemon_kwargs
        self._local = threading.local()
        self._all = []
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=workers)

    def _daemon(self) -> PobDaemon:
        d = getattr(self._local, "daemon", None)
        if d is None:
            d = PobDaemon(**self._kw)
            self._local.daemon = d
            with self._lock:
                self._all.append(d)
        return d

    def eval_xml(self, xml: str) -> dict:
        return self._daemon().eval_xml(xml)

    def map_eval(self, xmls: list) -> list:
        """Evaluate many XMLs in parallel across the pool."""
        return list(self._executor.map(self.eval_xml, xmls))

    def close(self):
        self._executor.shutdown(wait=True)
        for d in self._all:
            d.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
