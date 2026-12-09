"""Regular 2D elevation grid used for topography and the designed pit surface."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator, griddata


@dataclass
class Grid:
    """Elevation grid with cell centres at ``x0 + i*cell`` (columns) and ``y0 + j*cell`` (rows).

    Attributes:
        x0: easting of the first column centre (m).
        y0: northing of the first row centre (m).
        cell: cell size (m).
        z: elevations, shape ``(ny, nx)``; NaN where undefined.
    """

    x0: float
    y0: float
    cell: float
    z: np.ndarray

    @property
    def shape(self) -> tuple[int, int]:
        return self.z.shape  # type: ignore[return-value]

    @property
    def xs(self) -> np.ndarray:
        return self.x0 + self.cell * np.arange(self.z.shape[1])

    @property
    def ys(self) -> np.ndarray:
        return self.y0 + self.cell * np.arange(self.z.shape[0])

    def mesh(self) -> tuple[np.ndarray, np.ndarray]:
        """Return the x and y coordinates of every cell, each shaped like ``z``."""
        return np.meshgrid(self.xs, self.ys)

    def like(self, z: np.ndarray) -> Grid:
        """A grid with the same geometry and new values."""
        return Grid(self.x0, self.y0, self.cell, z)

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Bilinear elevation at points (NaN outside the grid)."""
        f = RegularGridInterpolator((self.ys, self.xs), self.z, bounds_error=False, fill_value=np.nan)
        return f(np.column_stack([np.asarray(y, float), np.asarray(x, float)]))

    @classmethod
    def from_points(cls, points: pd.DataFrame, cell: float) -> Grid:
        """Grid scattered ``x, y, z`` points (e.g. a surveyed topography) by linear interpolation.

        Args:
            points: DataFrame with columns ``x``, ``y``, ``z`` (m).
            cell: output cell size (m).

        Returns:
            The gridded surface; cells outside the points' convex hull are NaN.
        """
        for c in ("x", "y", "z"):
            if c not in points.columns:
                raise ValueError(f"points need columns x, y, z; missing {c!r}")
        x0, y0 = float(points.x.min()), float(points.y.min())
        nx = int(np.floor((points.x.max() - x0) / cell)) + 1
        ny = int(np.floor((points.y.max() - y0) / cell)) + 1
        gx, gy = np.meshgrid(x0 + cell * np.arange(nx), y0 + cell * np.arange(ny))
        z = griddata(points[["x", "y"]].to_numpy(), points.z.to_numpy(), (gx, gy), method="linear")
        return cls(x0, y0, cell, z)

    def to_points(self) -> pd.DataFrame:
        """Grid cells as a DataFrame with ``x, y, z`` (NaN cells dropped)."""
        gx, gy = self.mesh()
        df = pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": self.z.ravel()})
        return df.dropna().reset_index(drop=True)
