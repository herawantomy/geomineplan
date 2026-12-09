"""EBITDA: royalty, other ore cost and fixed opex default to 0, change only EBITDA (not ore, margin or optimiser)."""

import copy

import pytest

from geomineplan.config import config_from_dict
from geomineplan.evaluate import evaluate
from geomineplan.project import demo_project


def test_defaults_zero_and_ebitda_equals_margin():
    p = demo_project()
    s = evaluate(p.design, p.topo, p.blocks, p.config).summary
    assert p.config.royalty == p.config.other_cost_ore == p.config.fixed_cost == 0.0
    assert s["royalty"] == 0 and s["fixed_cost"] == 0
    assert s["ebitda"] == pytest.approx(s["margin"])
    assert s["ebitda"] == pytest.approx(s["revenue"] - s["total_cost"])


def test_royalty_and_costs_lower_ebitda():
    p = demo_project()
    base = evaluate(p.design, p.topo, p.blocks, p.config).summary
    cfg = copy.deepcopy(p.config)
    cfg.royalty, cfg.other_cost_ore, cfg.fixed_cost = 0.05, 2.0, 50e6
    s = evaluate(p.design, p.topo, p.blocks, cfg).summary
    assert s["royalty"] == pytest.approx(0.05 * s["revenue"], rel=1e-9)
    assert s["other_cost"] == pytest.approx(2.0 * s["ore_t"])
    assert s["ebitda"] == pytest.approx(s["revenue"] - s["royalty"] - s["other_cost"] - s["total_cost"] - 50e6)
    assert s["ore_t"] == base["ore_t"] and s["margin"] == pytest.approx(base["margin"])   # EBITDA settings only


def test_optimiser_ignores_ebitda_settings():
    from geomineplan.optimize import nested_pits

    p = demo_project()
    a, _, _ = nested_pits(p.blocks, p.topo, p.config, [1.0], cell=(20, 20, 10), slope_deg=50)
    cfg = copy.deepcopy(p.config)
    cfg.royalty, cfg.other_cost_ore, cfg.fixed_cost = 0.1, 5.0, 1e8
    b, _, _ = nested_pits(p.blocks, p.topo, cfg, [1.0], cell=(20, 20, 10), slope_deg=50)
    assert a.iloc[0].value_base_price == pytest.approx(b.iloc[0].value_base_price)


def test_royalty_must_be_a_fraction():
    with pytest.raises(ValueError):
        config_from_dict({"royalty": 5})
