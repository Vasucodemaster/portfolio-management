"""Dashboard backend: JSON API over the simulation + static hosting of the built React app.

    PYTHONPATH=src python -m pms.server [--host 127.0.0.1] [--port 8000] [--results results] [--static dashboard/dist]

Standard library only (http.server), so no new dependencies. On start it loads the last `make run`
output from results/; if there is none it runs a default simulation in memory. POST /api/simulate
starts a fresh run in a background thread; when it finishes it replaces the current run. Runs started
from the API stay in memory and never overwrite results/.

    GET  /api/health
    GET  /api/summary                    config, compliance, performance, market, rogue, aggregate series
    GET  /api/accounts                   50 rows: risk profile, values, return/risk stats, order counts
    GET  /api/accounts/<CLIENT-001>      one portfolio: profile, holdings (audit replay), NAV series, events
    GET  /api/orders/blocked?origin=pm|rogue&rule=R05_...&client=CLIENT-003
    GET  /api/audit                      hash chain re-verified on load, head, entry counts
    GET  /api/simulate                   status of the current/last background run
    POST /api/simulate  {"seed":7,"clients":50,"days":504,"fault_rate":0.01,"rogue_rate":0.2,"mode":"adaptive"}
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .config import SimConfig
from .dashboard_data import RunData

LIMITS = {"seed": (0, 2**31 - 1), "clients": (1, 200), "days": (30, 504),
          "fault_rate": (0.0, 0.5), "rogue_rate": (0.0, 1.0)}
DEFAULTS = {"seed": 7, "clients": 50, "days": 504, "fault_rate": 0.01, "rogue_rate": 0.2, "mode": "adaptive"}


def parse_sim_request(body: dict) -> SimConfig:
    """Validate a POST /api/simulate body. Raises ValueError with a readable message."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    unknown = set(body) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    p = {**DEFAULTS, **body}
    for k, (lo, hi) in LIMITS.items():
        v = p[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"{k} must be a number")
        if k in ("seed", "clients", "days") and int(v) != v:
            raise ValueError(f"{k} must be an integer")
        if not lo <= v <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}")
    if p["mode"] not in ("adaptive", "static"):
        raise ValueError("mode must be 'adaptive' or 'static'")
    return SimConfig(seed=int(p["seed"]), n_clients=int(p["clients"]), n_days=int(p["days"]),
                     feed_fault_rate=float(p["fault_rate"]), rogue_rate=float(p["rogue_rate"]), mode=p["mode"])


class State:
    """Current run plus at most one background simulation."""

    def __init__(self, run: RunData | None = None):
        self.lock = threading.Lock()
        self.run = run
        self.run_id = 1 if run else 0
        self.job: dict = {"state": "idle"}

    def start(self, cfg: SimConfig, block: bool = False) -> dict:
        with self.lock:
            if self.job.get("state") == "running":
                raise RuntimeError("a simulation is already running")
            self.job = {"state": "running", "started": time.time(),
                        "config": {"seed": cfg.seed, "clients": cfg.n_clients, "days": cfg.n_days,
                                   "fault_rate": cfg.feed_fault_rate, "rogue_rate": cfg.rogue_rate, "mode": cfg.mode}}
            job = dict(self.job)
        t = threading.Thread(target=self._work, args=(cfg,), daemon=True)
        t.start()
        if block:
            t.join()
        return job

    def _work(self, cfg: SimConfig) -> None:
        try:
            run = RunData.from_simulation(cfg)
            with self.lock:
                self.run, self.run_id = run, self.run_id + 1
                self.job = {**self.job, "state": "done", "finished": time.time(), "run_id": self.run_id,
                            "breaches": run.breaches, "chain_intact": bool(run.chain_ok)}
        except Exception as exc:  # report, keep serving the previous run
            traceback.print_exc()
            with self.lock:
                self.job = {**self.job, "state": "error", "finished": time.time(), "error": repr(exc)}


def make_handler(state: State, static_dir: str | None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "pms-dashboard/1.0"

        def log_message(self, fmt, *args):  # quieter console
            if not self.path.startswith("/api/simulate"):
                return
            super().log_message(fmt, *args)

        def _send(self, code: int, obj) -> None:
            data = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _err(self, code: int, msg: str) -> None:
            self._send(code, {"error": msg})

        def _run(self) -> RunData | None:
            with state.lock:
                return state.run

        def do_GET(self) -> None:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            path = u.path.rstrip("/") or "/"
            if not path.startswith("/api"):
                return self._static(path)
            if path == "/api/health":
                with state.lock:
                    return self._send(200, {"ok": True, "run_id": state.run_id, "job": state.job["state"]})
            if path == "/api/simulate":
                with state.lock:
                    return self._send(200, {**state.job, "run_id": state.run_id})
            run = self._run()
            if run is None:
                return self._err(503, "no run loaded yet; POST /api/simulate or wait for the first run")
            if path == "/api/summary":
                with state.lock:
                    rid = state.run_id
                return self._send(200, {**run.summary_view(), "run_id": rid})
            if path == "/api/accounts":
                return self._send(200, run.accounts())
            if path.startswith("/api/accounts/"):
                key = path.rsplit("/", 1)[-1]
                try:
                    c = int(key.split("-")[-1]) - 1
                except ValueError:
                    c = -1
                if not key.startswith("CLIENT-") or not 0 <= c < run.C:
                    return self._err(404, f"unknown account {key}")
                return self._send(200, run.account_detail(c))
            if path == "/api/orders/blocked":
                return self._send(200, run.blocked_orders(q.get("origin"), q.get("rule"), q.get("client")))
            if path == "/api/audit":
                return self._send(200, run.audit_status())
            return self._err(404, "not found")

        def do_POST(self) -> None:
            if urlparse(self.path).path.rstrip("/") != "/api/simulate":
                return self._err(404, "not found")
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10_000:
                return self._err(413, "body too large")
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                cfg = parse_sim_request(body)
            except (ValueError, json.JSONDecodeError) as exc:
                return self._err(400, str(exc))
            try:
                job = state.start(cfg)
            except RuntimeError as exc:
                return self._err(409, str(exc))
            self._send(202, job)

        def _static(self, path: str) -> None:
            if not static_dir or not os.path.isdir(static_dir):
                return self._err(404, "dashboard not built: run `make dashboard-build` or use the Vite dev server")
            root = os.path.realpath(static_dir)
            f = os.path.realpath(os.path.join(root, path.lstrip("/")))
            if not f.startswith(root + os.sep) or not os.path.isfile(f):
                f = os.path.join(root, "index.html")  # SPA fallback
            with open(f, "rb") as fh:
                data = fh.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mimetypes.guess_type(f)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def load_initial(results: str) -> State:
    if os.path.exists(os.path.join(results, "summary.json")) and os.path.exists(os.path.join(results, "nav.npz")) \
            and os.path.exists(os.path.join(results, "audit_log.jsonl")):
        print(f"[server] loading last run from {results}/")
        return State(RunData.from_results(results))
    print(f"[server] no complete run in {results}/; running the default simulation in memory")
    st = State()
    st.start(parse_sim_request({}), block=True)
    return st


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pms.server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--results", default="results")
    ap.add_argument("--static", default=os.path.join("dashboard", "dist"))
    a = ap.parse_args(argv)
    state = load_initial(a.results)
    httpd = ThreadingHTTPServer((a.host, a.port), make_handler(state, a.static))
    print(f"[server] dashboard on http://{a.host}:{a.port}/  (API under /api)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
