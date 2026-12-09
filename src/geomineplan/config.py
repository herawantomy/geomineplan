"""Planning parameters: geotechnical limits, equipment, prices, recoveries and unit costs.

Every number the checks and the economics use comes from here, normally from a YAML file. The defaults are
placeholders for the synthetic demo, not recommendations for any real pit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class GeotechDomain:
    """Allowable slope geometry for one geotechnical domain (rock behind a wall).

    Attributes:
        batter_max: maximum bench face (batter) angle (degrees).
        ira_max: maximum inter-ramp angle (degrees).
        overall_max: maximum overall slope angle, floor toe to crest (degrees).
        berm_min: minimum catch-berm width (m).
    """

    batter_max: float = 75.0
    ira_max: float = 55.0
    overall_max: float = 50.0
    berm_min: float = 6.0


@dataclass
class Commodity:
    """Price and recovery of one paid element.

    Attributes:
        column: grade column in the block model.
        unit: ``"g/t"`` (sold per troy ounce) or ``"%"`` (sold per tonne of metal).
        price: per troy ounce (g/t elements) or per tonne of metal (% elements).
        recovery: process recovery, 0-1.
        selling_cost: selling / refining cost as a fraction of revenue, 0-1.
    """

    column: str
    unit: str
    price: float
    recovery: float
    selling_cost: float = 0.0


@dataclass
class PlanConfig:
    """All parameters of a pit check.

    Attributes:
        geotech: allowable geometry per domain; ``"default"`` applies to unknown domains.
        domain_column: block-model column with the geotechnical domain (optional).
        density_column: block-model column with density (t/m3).
        block_model_type: ``"full"`` (every block, ore and waste) or ``"ore_only"`` (only blocks inside ore
            shells; ``density_column`` may hold density x in-shell fraction). For ore-only models waste is the
            pit volume not taken by ore, at ``waste_density``.
        ore_density: density used to turn ore tonnes back into volume for ore-only models (t/m3).
        waste_density: in-situ waste density for ore-only models (t/m3).
        commodities: paid elements.
        mining_cost_ore: mining cost per tonne of ore.
        mining_cost_waste: mining cost per tonne of waste.
        mining_cost_per_bench: extra mining cost per tonne for every bench below the crest (haulage).
        processing_cost: processing cost per tonne of ore.
        ga_cost: general and administration cost per tonne of ore.
        royalty: EBITDA only - royalty (and any other revenue-based levy) as a fraction of revenue, 0-1.
        other_cost_ore: EBITDA only - any other operating cost per tonne of ore (ore haulage, tailings ...).
        fixed_cost: EBITDA only - fixed operating cost for the whole plan (not per tonne).
            These three do not change the cut-off, the optimiser or the margin used for the wall colours.
        dilution: mining dilution, fraction added to ore tonnes at zero grade.
        mining_recovery: fraction of ore recovered by mining.
        truck_width: haul truck operating width (m).
        min_mining_width: minimum floor width for the loading fleet (m).
        ramp_grade_max: maximum allowed ramp grade (%).
        tolerance_deg: an angle within this margin below its limit is yellow (degrees).
        tolerance_berm: a berm up to this fraction below its minimum is yellow; more is red.
        margin_yellow: a wall whose margin is within this fraction of its revenue (or negative up to it) is yellow.
        currency: money label in reports.
    """

    geotech: dict[str, GeotechDomain] = field(default_factory=lambda: {"default": GeotechDomain()})
    domain_column: str = "domain"
    density_column: str = "density"
    block_model_type: str = "full"
    ore_density: float = 2.7
    waste_density: float = 2.7
    commodities: list[Commodity] = field(default_factory=lambda: [
        Commodity("au", "g/t", price=2300.0, recovery=0.90, selling_cost=0.02)])
    mining_cost_ore: float = 3.0
    mining_cost_waste: float = 2.5
    mining_cost_per_bench: float = 0.03
    processing_cost: float = 18.0
    ga_cost: float = 4.0
    royalty: float = 0.0
    other_cost_ore: float = 0.0
    fixed_cost: float = 0.0
    dilution: float = 0.05
    mining_recovery: float = 0.95
    truck_width: float = 6.0
    min_mining_width: float = 30.0
    ramp_grade_max: float = 10.0
    tolerance_deg: float = 2.0
    tolerance_berm: float = 0.10
    margin_yellow: float = 0.10
    currency: str = "USD"

    def ore_cost(self) -> float:
        """Cost per tonne of ore that the ore must pay to be ore (the marginal cut-off): processing + G&A."""
        return float(self.processing_cost + self.ga_cost)

    def domain(self, name: Any) -> GeotechDomain:
        """Allowable geometry for a domain name (``"default"`` if unknown)."""
        return self.geotech.get(str(name), self.geotech["default"])


def config_from_dict(d: dict[str, Any]) -> PlanConfig:
    """Build a :class:`PlanConfig` from a mapping (as read from YAML).

    Raises:
        ValueError: unknown keys, a missing ``default`` geotech domain, an invalid commodity unit or block-model type.
    """
    cfg = PlanConfig()
    if "geotech" in d:
        cfg.geotech = {str(k): GeotechDomain(**v) for k, v in d["geotech"].items()}
        if "default" not in cfg.geotech:
            raise ValueError("geotech needs a 'default' domain")
    if "commodities" in d:
        cfg.commodities = [Commodity(**c) for c in d["commodities"]]
    for k, v in d.items():
        if k in ("geotech", "commodities"):
            continue
        if not hasattr(cfg, k):
            raise ValueError(f"unknown config key {k!r}")
        setattr(cfg, k, v)
    for c in cfg.commodities:
        if c.unit not in ("g/t", "%"):
            raise ValueError(f"commodity {c.column}: unit must be 'g/t' or '%', got {c.unit!r}")
    if not 0.0 <= float(cfg.royalty) < 1.0:
        raise ValueError("royalty must be a fraction from 0 to below 1 (e.g. 0.05 for 5 %)")
    if cfg.block_model_type not in ("full", "ore_only"):
        raise ValueError("block_model_type must be 'full' or 'ore_only'")
    return cfg


def load_config(path: str | Path | None = None, **overrides: Any) -> PlanConfig:
    """Load a YAML config (or the defaults) and apply keyword overrides.

    Args:
        path: YAML file; ``None`` uses the built-in demo defaults. A ``plan:`` section is used if present.
        **overrides: top-level keys to replace, e.g. ``processing_cost=20``.

    Returns:
        The planning configuration.
    """
    d: dict[str, Any] = {}
    if path is not None:
        with open(path, encoding="utf-8") as fh:
            d = yaml.safe_load(fh) or {}
        d = d.get("plan", d)
    d = {k: v for k, v in d.items() if k not in ("design", "inputs")}
    d.update(overrides)
    return config_from_dict(d)
