"""The per-client accounts layout written to results/accounts_layout.json."""
import json
import re

import numpy as np
import pytest

from pms import cli
from pms.layout import build_accounts_layout, client_key, money

MONEY = re.compile(r"^-?\d+\.\d{6}$")


@pytest.fixture(scope="module")
def layout(full_stress_run):
    cfg, res, v = full_stress_run
    return build_accounts_layout(res, v["breaches"]), res


def test_header_fields(layout):
    lay, _ = layout
    assert lay["account_count"] == 50
    assert lay["simulation_months"] == 24
    assert lay["trading_days"] == 504
    assert list(lay)[:3] == ["account_count", "simulation_months", "trading_days"]


def test_initial_values_keys_and_format(layout):
    lay, _ = layout
    iv = lay["initial_values"]
    assert list(iv) == [f"CLIENT-{i:03d}" for i in range(1, 51)]
    for k, val in iv.items():
        assert isinstance(val, str) and MONEY.match(val), (k, val)
        assert float(val) > 0


def test_initial_values_match_client_book(layout):
    lay, res = layout
    expected = res.book.initial_cash + res.book.legacy_value.sum(axis=1)
    got = np.array([float(x) for x in lay["initial_values"].values()])
    np.testing.assert_allclose(got, expected, atol=1e-6)
    assert float(lay["total_initial_value"]) == pytest.approx(expected.sum(), abs=1e-3)


def test_final_values_and_flows_match_run(layout):
    lay, res = layout
    for name in ("final_values", "net_external_flows"):
        assert list(lay[name]) == list(lay["initial_values"])
        assert all(MONEY.match(x) for x in lay[name].values())
    np.testing.assert_allclose([float(x) for x in lay["final_values"].values()], res.nav[:, -1], atol=1e-6)
    np.testing.assert_allclose([float(x) for x in lay["net_external_flows"].values()], res.flows.sum(1), atol=1e-6)
    assert all(1 <= s <= 5 for s in lay["risk_scores"].values())
    assert lay["compliance_breaches"] == 0


def test_helpers():
    assert client_key(0) == "CLIENT-001" and client_key(49) == "CLIENT-050"
    assert money(1433912) == "1433912.000000"
    assert money(0.1234567) == "0.123457"


def test_cli_writes_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "OUT", str(tmp_path))
    rc = cli.main(["run", "--clients", "3", "--days", "42", "--seed", "5"])
    assert rc == 0
    lay = json.loads((tmp_path / "accounts_layout.json").read_text())
    assert lay["account_count"] == 3 and lay["simulation_months"] == 2
    assert list(lay["initial_values"]) == ["CLIENT-001", "CLIENT-002", "CLIENT-003"]
