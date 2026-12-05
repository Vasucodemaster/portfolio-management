"""Dashboard backend: audit-replay read model and the JSON API (pms.dashboard_data, pms.server)."""
import json
import os
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from pms.cli import _run
from pms.config import SimConfig
from pms.dashboard_data import RunData
from pms.layout import build_accounts_layout
from pms.server import State, make_handler, parse_sim_request
from http.server import ThreadingHTTPServer

SMALL = dict(seed=3, n_clients=6, n_days=60, feed_fault_rate=0.02, rogue_rate=0.5)


@pytest.fixture(scope="module")
def written_run(tmp_path_factory):
    """A small run written to disk exactly the way `pms.cli run` writes results/."""
    d = tmp_path_factory.mktemp("results")
    s, res = _run(SimConfig(**SMALL))
    (d / "summary.json").write_text(json.dumps(s, default=str))
    res.audit.write_jsonl(str(d / "audit_log.jsonl"))
    np.savez_compressed(d / "nav.npz", nav=res.nav, flows=res.flows)
    (d / "accounts_layout.json").write_text(json.dumps(build_accounts_layout(res, 0)))
    return d, res


def test_audit_replay_matches_ledger(written_run):
    d, res = written_run
    run = RunData.from_results(str(d))
    led = res.gate.ledger
    assert run.chain_ok and run.audit_head == res.audit.head
    assert np.array_equal(run.holdings, np.array([led.holdings(c) for c in range(run.C)]))
    for c in range(run.C):
        assert run.account_detail(c)["cash_implied"] == pytest.approx(led.cash(c), abs=0.01)


def test_tampered_log_is_reported(written_run, tmp_path):
    d, _ = written_run
    for f in os.listdir(d):
        (tmp_path / f).write_bytes((d / f).read_bytes())
    lines = (tmp_path / "audit_log.jsonl").read_text().splitlines()
    lines[10] = lines[10].replace('"day":0', '"day":1', 1)
    (tmp_path / "audit_log.jsonl").write_text("\n".join(lines) + "\n")
    run = RunData.from_results(str(tmp_path))
    assert not run.chain_ok and run.audit_status()["first_bad_entry"] == 10


def test_views_are_strict_json(written_run):
    run = RunData.from_results(str(written_run[0]))
    json.dumps(run.summary_view(), allow_nan=False)
    json.dumps(run.accounts(), allow_nan=False)
    for c in range(run.C):
        json.dumps(run.account_detail(c), allow_nan=False)
    assert len(run.accounts()) == SMALL["n_clients"]
    assert all(b["origin"] == "rogue" for b in run.blocked_orders(origin="rogue"))


@pytest.mark.parametrize("body", [{"clients": 0}, {"days": 10_000}, {"rogue_rate": 2}, {"mode": "yolo"},
                                  {"seed": 1.5}, {"clients": True}, {"bogus": 1}, []])
def test_simulate_request_validation(body):
    with pytest.raises(ValueError):
        parse_sim_request(body)


def test_http_api_end_to_end(written_run):
    state = State(RunData.from_results(str(written_run[0])))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state, None))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert call("/api/summary")[1]["compliance"]["breaches_independent_audit"] == 0
        assert len(call("/api/accounts")[1]) == SMALL["n_clients"]
        code, acc = call("/api/accounts/CLIENT-002")
        assert code == 200 and acc["id"] == "CLIENT-002" and len(acc["series"]["nav"]) == SMALL["n_days"]
        assert call("/api/accounts/CLIENT-999")[0] == 404
        assert call("/api/audit")[1]["chain_intact"] is True
        assert call("/api/simulate", {"clients": -1})[0] == 400
        code, job = call("/api/simulate", {"seed": 5, "clients": 4, "days": 40, "rogue_rate": 0.5})
        assert code == 202 and job["state"] == "running"
        for _ in range(300):
            st = call("/api/simulate")[1]
            if st["state"] != "running":
                break
            time.sleep(0.1)
        assert st["state"] == "done" and st["breaches"] == 0 and st["run_id"] == 2
        assert len(call("/api/accounts")[1]) == 4
    finally:
        httpd.shutdown()
