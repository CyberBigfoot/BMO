"""Measurement math + formatting for the distance/area tools.

PDF user space is 72 points per inch; results are shown in both metric and
imperial so no unit setting is needed.
"""
from __future__ import annotations

import math

PT_PER_INCH = 72.0
CM_PER_INCH = 2.54


def distance_pts(p0, p1) -> float:
    """Euclidean distance between two points (any objects with .x/.y), in pt."""
    return math.hypot(p1.x - p0.x, p1.y - p0.y)


def pts_to_cm(pts: float) -> float:
    return pts / PT_PER_INCH * CM_PER_INCH


def pts_to_inch(pts: float) -> float:
    return pts / PT_PER_INCH


def format_distance(pts: float) -> str:
    """e.g. ``5.08 cm (2.00 in)``."""
    return f"{pts_to_cm(pts):.2f} cm ({pts_to_inch(pts):.2f} in)"


def format_area(pts2: float) -> str:
    """Area given in square points, e.g. ``25.81 cm² (4.00 in²)``."""
    sq_in = pts2 / (PT_PER_INCH ** 2)
    sq_cm = sq_in * (CM_PER_INCH ** 2)
    return f"{sq_cm:.2f} cm² ({sq_in:.2f} in²)"


def rect_area_pts(width: float, height: float) -> float:
    return abs(width) * abs(height)


def rect_perimeter_pts(width: float, height: float) -> float:
    return 2 * (abs(width) + abs(height))
