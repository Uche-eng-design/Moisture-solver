"""Compare sampled external CFD fields against tetrahedral cell results."""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree


def compare_tetra_temperature(path: str | Path, mesh, result, max_distance_m: float):
    """Compare CSV samples with nearest-cell, time-interpolated temperature.

    CSV columns are time_s,x_m,y_m,z_m,temperature_c. Samples outside the
    permitted distance or time range are rejected. Each sample has equal weight.
    """
    if not np.isfinite(max_distance_m) or max_distance_m <= 0:
        raise ValueError("Maximum mapping distance must be positive and finite.")
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = ("time_s", "x_m", "y_m", "z_m", "temperature_c")
        if not reader.fieldnames or not set(required) <= set(reader.fieldnames):
            raise ValueError("CSV requires time_s,x_m,y_m,z_m,temperature_c columns.")
        try:
            rows = np.asarray([[float(row[key]) for key in required] for row in reader], dtype=float)
        except (TypeError, ValueError) as exc:
            raise ValueError("Comparison CSV contains a nonnumeric value.") from exc
    if rows.ndim != 2 or rows.shape[1] != 5 or not len(rows) or np.any(~np.isfinite(rows)):
        raise ValueError("Comparison CSV must contain finite samples.")
    times = rows[:, 0]
    if np.any(times < result.times_s[0]) or np.any(times > result.times_s[-1]):
        raise ValueError("Reference times must lie within the simulated time range.")
    distance, cell = cKDTree(mesh.centres).query(rows[:, 1:4])
    if np.any(distance > max_distance_m):
        raise ValueError(f"Reference sample is {distance.max():.5g} m from the nearest cell, above the selected limit.")
    prediction = np.array([np.interp(time, result.times_s, result.temperature_c[:, index])
                           for time, index in zip(times, cell)])
    error = prediction - rows[:, 4]
    return {"samples": len(error), "bias_c": float(np.mean(error)),
            "mae_c": float(np.mean(np.abs(error))), "rmse_c": float(np.sqrt(np.mean(error**2))),
            "max_abs_error_c": float(np.max(np.abs(error))), "max_distance_m": float(distance.max())}
