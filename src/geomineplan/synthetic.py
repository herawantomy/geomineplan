"""Synthetic demo data: a hill with an ore lens under it, so everything runs without private data."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .design import PitDesign
from .grid import Grid


def demo_topography(cell: float = 5.0, size: float = 1200.0, seed: int = 7) -> Grid:
    """A hill rising to the north-east with some gentle relief (local coordinates, m)."""
    rng = np.random.default_rng(seed)
    n = int(size / cell) + 1
    xs = np.arange(n) * cell
    gx, gy = np.meshgrid(xs, xs)
    z = 400 + 0.04 * gx + 0.06 * gy + 25 * np.exp(-((gx - 800) ** 2 + (gy - 850) ** 2) / 2 / 180 ** 2)
    for _ in range(6):
        cx, cy, r, h = rng.uniform(0, size), rng.uniform(0, size), rng.uniform(80, 250), rng.uniform(-6, 8)
        z += h * np.exp(-((gx - cx) ** 2 + (gy - cy) ** 2) / 2 / r ** 2)
    return Grid(0.0, 0.0, cell, z)


def demo_blocks(block: float = 10.0, seed: int = 11) -> pd.DataFrame:
    """A full block model (ore and waste) with a dipping gold lens; columns x, y, z, dx, dy, dz, au, density, domain."""
    rng = np.random.default_rng(seed)
    xs = np.arange(300, 900, block) + block / 2
    ys = np.arange(300, 900, block) + block / 2
    zs = np.arange(150, 480, block) + block / 2
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    # lens: plane dipping 60 deg to the east, centred at (600, 600, 330)
    dist = (gx - 600) * np.sin(np.radians(60)) - (gz - 330) * np.cos(np.radians(60))
    along = np.hypot(gy - 600, (gz - 330) / 1.3)
    au = 3.5 * np.exp(-(dist / 22) ** 2) * np.exp(-(along / 190) ** 2)
    au = au * rng.lognormal(0, 0.35, au.shape) + rng.lognormal(np.log(0.03), 0.5, au.shape)
    df = pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": gz.ravel(), "au": au.ravel()})
    df["dx"] = df["dy"] = df["dz"] = block
    df["density"] = np.where(df.z > 420, 2.3, 2.7)
    df["domain"] = np.where(df.x < 600, "west", "east")
    return df


def demo_design() -> PitDesign:
    """A starting pit floor over the lens."""
    return PitDesign(floor=[(540, 520), (660, 520), (680, 600), (660, 690), (540, 690), (520, 600)],
                     floor_rl=300.0, bench_height=10.0, batter=65.0, berm=6.0, ramp_width=20.0, ramp_grade=10.0,
                     name="demo")
