"""Flower coordinates and nearest valid targets; no devices or UI imports."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Flower:
    row: int
    column: int
    x: float
    y: float

    @property
    def position(self):
        return self.x, self.y


@dataclass(frozen=True)
class FlowerGrid:
    rows: int = 5
    columns: int = 5
    spacing: float = 25.0

    def __post_init__(self):
        if any(type(n) is not int or not 1 <= n <= 10_000 for n in (self.rows, self.columns)):
            raise ValueError('Flower rows and columns must be whole numbers from 1 to 10,000.')
        if (isinstance(self.spacing, bool) or not isinstance(self.spacing, (int, float))
                or not math.isfinite(self.spacing) or not 0.001 <= self.spacing <= 1_000_000):
            raise ValueError('Flower spacing must be finite and between 0.001 and 1,000,000 mm.')
        if max(self.rows - 1, self.columns - 1) * self.spacing > 1_000_000:
            raise ValueError('Flower coordinates must stay within 1,000,000 mm.')

    @property
    def extents(self):
        return 0.0, (self.columns - 1) * self.spacing, 0.0, (self.rows - 1) * self.spacing

    def point(self, row, column):
        if not (type(row) is int and type(column) is int
                and 1 <= row <= self.rows and 1 <= column <= self.columns):
            raise ValueError('Flower row or column is outside the grid.')
        return Flower(row, column, (column - 1) * self.spacing, (row - 1) * self.spacing)

    def index_ranges(self, bounds=None):
        """Inclusive zero-based row/column intervals, or None if no flower fits."""
        if bounds is None:
            return 0, self.rows - 1, 0, self.columns - 1
        x0, x1, y0, y1 = bounds
        if not all(math.isfinite(v) for v in bounds) or x0 > x1 or y0 > y1:
            raise ValueError('Invalid flower selection bounds.')
        # Only compensate floating-point arithmetic at an exact lattice edge;
        # this is not permission to move beyond the machine's actual rectangle.
        eps = 1e-10
        c0, c1 = max(0, math.ceil(x0 / self.spacing - eps)), min(self.columns - 1, math.floor(x1 / self.spacing + eps))
        r0, r1 = max(0, math.ceil(y0 / self.spacing - eps)), min(self.rows - 1, math.floor(y1 / self.spacing + eps))
        return None if c0 > c1 or r0 > r1 else (r0, r1, c0, c1)

    def nearest(self, position, bounds=None):
        if len(position) != 2 or not all(math.isfinite(v) for v in position):
            raise ValueError('Flower input position must contain finite X/Y coordinates.')
        ranges = self.index_ranges(bounds)
        if ranges is None:
            return None
        r0, r1, c0, c1 = ranges
        # Exactly halfway selects the higher row/column, consistently on all OSes.
        column = max(c0, min(c1, math.floor(position[0] / self.spacing + 0.5)))
        row = max(r0, min(r1, math.floor(position[1] / self.spacing + 0.5)))
        return self.point(row + 1, column + 1)

    def clamp_cursor(self, position, bounds=None):
        ranges = self.index_ranges(bounds)
        if ranges is None:
            return None
        r0, r1, c0, c1 = ranges
        return (max(c0 * self.spacing, min(c1 * self.spacing, position[0])),
                max(r0 * self.spacing, min(r1 * self.spacing, position[1])))

    def visible_flowers(self, view_bounds, max_points=2000):
        """Bound drawing work even for a 10,000 × 10,000 configuration."""
        ranges = self.index_ranges(view_bounds)
        if ranges is None or max_points < 1:
            return
        r0, r1, c0, c1 = ranges
        stride = max(1, math.ceil(math.sqrt((r1 - r0 + 1) * (c1 - c0 + 1) / max_points)))
        count = 0
        for row in range(r0, r1 + 1, stride):
            for column in range(c0, c1 + 1, stride):
                if count >= max_points:
                    return
                yield self.point(row + 1, column + 1)
                count += 1
