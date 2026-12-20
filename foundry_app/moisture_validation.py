"""Compare 1D/3D moisture-model states with coordinate-tagged sand samples."""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from pathlib import Path

import numpy as np


def read_moisture_samples_csv(path: str | Path, *, dimensions: int = 3) -> list[dict]:
    """Read gravimetric moisture observations with explicit units and basis.

    For 3D, required columns are ``sample_id,time_s,x_m,y_m,z_m,
    moisture_kg_per_kg_dry_sand,measurement_basis``. For 1D, omit y_m and
    z_m. Basis is either ``mobile_liquid`` or ``total_mobile_water``.
    """
    if dimensions not in (1, 3):
        raise ValueError("Moisture sample comparison supports the 1D or 3D model.")
    source = Path(path)
    try:
        content = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        content = source.read_text(encoding="cp1252")
    with io.StringIO(content, newline="") as stream:
        reader = csv.DictReader(stream)
        headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        coordinates = ("x_m",) if dimensions == 1 else ("x_m", "y_m", "z_m")
        numeric_fields = ("time_s", *coordinates, "moisture_kg_per_kg_dry_sand")
        required = ("sample_id", *numeric_fields, "measurement_basis")
        missing = [name for name in required if name not in headers]
        if missing:
            raise ValueError("Moisture-sample CSV is missing required explicit-unit columns: " + ", ".join(missing))
        observations = []
        for line_number, row in enumerate(reader, start=2):
            if not row or all(value is None or not str(value).strip() for value in row.values()):
                continue
            sample_id = str(row[headers["sample_id"]]).strip()
            basis = str(row[headers["measurement_basis"]]).strip().lower()
            if not sample_id:
                raise ValueError(f"{source.name}, row {line_number}: sample_id cannot be blank.")
            if basis not in {"mobile_liquid", "total_mobile_water"}:
                raise ValueError(f"{source.name}, row {line_number}: measurement_basis must be mobile_liquid or total_mobile_water.")
            try:
                values = {key: float(row[headers[key]]) for key in numeric_fields}
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f"{source.name}, row {line_number}: time, coordinates and moisture must be numeric.") from exc
            if any(not math.isfinite(value) for value in values.values()):
                raise ValueError(f"{source.name}, row {line_number}: all measurements must be finite.")
            if values["time_s"] < 0 or values["moisture_kg_per_kg_dry_sand"] < 0:
                raise ValueError(f"{source.name}, row {line_number}: time and moisture cannot be negative.")
            observations.append({"sample_id": sample_id, **values, "measurement_basis": basis})
    if not observations:
        raise ValueError(f"{source.name}: no moisture observations found.")
    return observations


def compare_3d_moisture_samples(result, observations: list[dict], *, max_mapping_distance_m: float):
    """Map measured moisture samples to nearest sand cells and compare in time.

    Model and measurement moisture are both reported as kg water/kg dry sand.
    ``total_mobile_water`` compares model liquid plus vapour; it excludes bound
    water exactly as the model does.
    """
    if not math.isfinite(max_mapping_distance_m) or max_mapping_distance_m < 0:
        raise ValueError("Maximum sample-to-cell-centre distance must be finite and non-negative.")
    if not observations:
        raise ValueError("Provide at least one moisture sample.")
    times = np.asarray(result.times_s, dtype=float)
    if times.ndim != 1 or times.size < 2 or not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("The moisture result needs at least two strictly increasing finite times.")
    nz, ny, nx = result.grid_shape
    if (np.asarray(result.liquid_water_kg_m3).shape != (times.size, nz, ny, nx)
            or np.asarray(result.vapour_water_kg_m3).shape != (times.size, nz, ny, nx)):
        raise ValueError("Moisture result field dimensions do not match its grid metadata.")
    density = float(result.config.dry_bulk_density_kg_m3)
    if not math.isfinite(density) or density <= 0:
        raise ValueError("Dry bulk density must be positive and finite.")
    dx, dy, dz = (result.lengths_m[0] / nx, result.lengths_m[1] / ny, result.lengths_m[2] / nz)
    sand_indices = np.argwhere(result.sand_mask)
    if sand_indices.size == 0:
        raise ValueError("The model result contains no sand cells.")
    centers = np.column_stack(((sand_indices[:, 2] + .5) * dx,
                               (sand_indices[:, 1] + .5) * dy,
                               (sand_indices[:, 0] + .5) * dz))
    ids_at_time = set()
    output = []
    grouped = defaultdict(list)
    for row_number, sample in enumerate(observations, start=1):
        try:
            sample_id = str(sample["sample_id"]).strip()
            time_s = float(sample["time_s"])
            point = np.asarray([sample["x_m"], sample["y_m"], sample["z_m"]], dtype=float)
            measured = float(sample["moisture_kg_per_kg_dry_sand"])
            basis = str(sample["measurement_basis"]).strip().lower()
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Observation {row_number} is missing valid required fields.") from exc
        if (not sample_id or not math.isfinite(time_s) or not np.all(np.isfinite(point))
                or not math.isfinite(measured) or measured < 0
                or basis not in {"mobile_liquid", "total_mobile_water"}):
            raise ValueError(f"Observation {row_number} has invalid ID, time, coordinates, moisture or measurement basis.")
        if time_s < times[0] or time_s > times[-1]:
            raise ValueError(f"Sample {sample_id!r} at {time_s:g} s is outside the model time range {times[0]:g}–{times[-1]:g} s.")
        if np.any(point < 0) or point[0] > result.lengths_m[0] or point[1] > result.lengths_m[1] or point[2] > result.lengths_m[2]:
            raise ValueError(f"Sample {sample_id!r} lies outside the modeled mould block.")
        if result.config.cavity_bounds_m is not None:
            x0, x1, y0, y1, z0, z1 = result.config.cavity_bounds_m
            if x0 < point[0] < x1 and y0 < point[1] < y1 and z0 < point[2] < z1:
                raise ValueError(f"Sample {sample_id!r} lies inside the modeled casting cavity, not within sand.")
        key = (sample_id, time_s)
        if key in ids_at_time:
            raise ValueError(f"Sample {sample_id!r} has duplicate observations at {time_s:g} s.")
        ids_at_time.add(key)
        distances = np.linalg.norm(centers - point, axis=1)
        local = int(np.argmin(distances))
        distance = float(distances[local])
        if distance > max_mapping_distance_m:
            raise ValueError(f"Sample {sample_id!r} is {distance:g} m from the nearest sand-cell centre, beyond the {max_mapping_distance_m:g} m limit.")
        k, j, i = map(int, sand_indices[local])
        if basis == "mobile_liquid":
            field = result.liquid_water_kg_m3[:, k, j, i] / density
        else:
            field = (result.liquid_water_kg_m3[:, k, j, i] + result.vapour_water_kg_m3[:, k, j, i]) / density
        predicted = float(np.interp(time_s, times, field))
        if not math.isfinite(predicted):
            raise ValueError(f"Model moisture at the mapped cell for sample {sample_id!r} is not finite.")
        record = {
            "sample_id": sample_id, "time_s": time_s,
            "measurement_basis": basis,
            "measured_moisture_kg_per_kg_dry_sand": measured,
            "predicted_moisture_kg_per_kg_dry_sand": predicted,
            "residual_predicted_minus_measured_kg_per_kg_dry_sand": predicted - measured,
            "sample_x_m": float(point[0]), "sample_y_m": float(point[1]), "sample_z_m": float(point[2]),
            "mapped_x_m": float(centers[local, 0]), "mapped_y_m": float(centers[local, 1]),
            "mapped_z_m": float(centers[local, 2]), "mapping_distance_m": distance,
            "mapped_cell_i": i, "mapped_cell_j": j, "mapped_cell_k": k,
        }
        output.append(record)
        grouped[basis].append(record)

    metrics = []
    for basis, records in sorted(grouped.items()):
        residuals = np.asarray([item["residual_predicted_minus_measured_kg_per_kg_dry_sand"] for item in records])
        metrics.append({
            "measurement_basis": basis, "sample_count": len(records),
            "bias_predicted_minus_measured_kg_per_kg_dry_sand": float(np.mean(residuals)),
            "mean_absolute_error_kg_per_kg_dry_sand": float(np.mean(np.abs(residuals))),
            "root_mean_square_error_kg_per_kg_dry_sand": float(np.sqrt(np.mean(residuals ** 2))),
            "maximum_absolute_error_kg_per_kg_dry_sand": float(np.max(np.abs(residuals))),
        })
    metadata = {
        "format": "foundry-3d-moisture-validation-comparison",
        "format_version": 1,
        "residual_sign": "predicted minus measured",
        "model_time_method": "linear interpolation between saved model states; no extrapolation",
        "spatial_mapping": "nearest sand-cell centre in Euclidean distance; no sub-cell interpolation",
        "maximum_mapping_distance_m": max_mapping_distance_m,
        "dry_bulk_density_kg_m3": density,
        "aggregate_metric_weighting": "each accepted sample row contributes equally; samples are grouped by declared measurement basis",
        "basis_definitions": {
            "mobile_liquid": "model liquid inventory only divided by dry bulk density",
            "total_mobile_water": "model liquid plus vapour inventory divided by dry bulk density; bound/clay water is excluded",
        },
        "metrics": metrics,
        "limitations": [
            "This comparison report does not establish model validation; compare against independent data and agreed acceptance criteria.",
            "Gravimetric sampling may include bound/clay water or represent a finite sample volume; this model represents only uniform initial mobile water and a single mapped cell centre.",
            "Sample locations, dry-basis conversion, moisture basis, timing and measurement uncertainty must be documented by the user.",
            "Nearest-cell mapping and time interpolation do not represent spatial averaging over the physical sample volume.",
            "The experimental moisture model omits bound-water release, liquid migration, gas mixture transport and kinetic effects.",
        ],
    }
    return output, metadata


def compare_1d_moisture_samples(result, observations: list[dict], *, dry_bulk_density_kg_m3: float,
                               max_mapping_distance_m: float):
    """Compare x-coordinate gravimetric samples with a 1D column history."""
    if not math.isfinite(max_mapping_distance_m) or max_mapping_distance_m < 0:
        raise ValueError("Maximum sample-to-cell-centre distance must be finite and non-negative.")
    if not math.isfinite(dry_bulk_density_kg_m3) or dry_bulk_density_kg_m3 <= 0:
        raise ValueError("Dry bulk density must be positive and finite.")
    if not observations or not result.samples:
        raise ValueError("Provide completed 1D model results and at least one moisture observation.")
    times = np.asarray(sorted({float(sample.time_s) for sample in result.samples}), dtype=float)
    centres = np.asarray(sorted({float(sample.x_m) for sample in result.samples}), dtype=float)
    if times.size < 2 or np.any(np.diff(times) <= 0) or centres.size == 0:
        raise ValueError("The 1D result must contain at least two output times and sand-cell centres.")
    sample_lookup = {}
    for sample in result.samples:
        key = (float(sample.time_s), float(sample.x_m))
        if key in sample_lookup:
            raise ValueError("The 1D model result contains duplicate time/cell records.")
        sample_lookup[key] = sample
    liquid = np.empty((times.size, centres.size), dtype=float)
    total = np.empty_like(liquid)
    for ti, time_s in enumerate(times):
        for xi, x_m in enumerate(centres):
            sample = sample_lookup.get((float(time_s), float(x_m)))
            if sample is None:
                raise ValueError("The 1D result has missing cell records at one or more output times.")
            liquid[ti, xi] = sample.liquid_water_kg_m3 / dry_bulk_density_kg_m3
            total[ti, xi] = (sample.liquid_water_kg_m3 + sample.vapour_water_kg_m3) / dry_bulk_density_kg_m3

    seen = set()
    output = []
    grouped = defaultdict(list)
    for row_number, item in enumerate(observations, start=1):
        try:
            sample_id = str(item["sample_id"]).strip()
            time_s = float(item["time_s"])
            x_m = float(item["x_m"])
            measured = float(item["moisture_kg_per_kg_dry_sand"])
            basis = str(item["measurement_basis"]).strip().lower()
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Observation {row_number} is missing valid required fields.") from exc
        if (not sample_id or not all(math.isfinite(value) for value in (time_s, x_m, measured))
                or measured < 0 or basis not in {"mobile_liquid", "total_mobile_water"}):
            raise ValueError(f"Observation {row_number} has invalid ID, time, coordinate, moisture or measurement basis.")
        if time_s < times[0] or time_s > times[-1]:
            raise ValueError(f"Sample {sample_id!r} at {time_s:g} s is outside the model time range {times[0]:g}–{times[-1]:g} s.")
        if x_m < 0 or x_m > centres[-1] + result.cell_width_m / 2:
            raise ValueError(f"Sample {sample_id!r} lies outside the 1D sand column.")
        key = (sample_id, time_s)
        if key in seen:
            raise ValueError(f"Sample {sample_id!r} has duplicate observations at {time_s:g} s.")
        seen.add(key)
        xi = int(np.argmin(np.abs(centres - x_m)))
        distance = float(abs(centres[xi] - x_m))
        if distance > max_mapping_distance_m:
            raise ValueError(f"Sample {sample_id!r} is {distance:g} m from the nearest sand-cell centre, beyond the {max_mapping_distance_m:g} m limit.")
        field = liquid[:, xi] if basis == "mobile_liquid" else total[:, xi]
        predicted = float(np.interp(time_s, times, field))
        if not math.isfinite(predicted):
            raise ValueError(f"Model moisture at the mapped cell for sample {sample_id!r} is not finite.")
        record = {
            "sample_id": sample_id, "time_s": time_s, "measurement_basis": basis,
            "measured_moisture_kg_per_kg_dry_sand": measured,
            "predicted_moisture_kg_per_kg_dry_sand": predicted,
            "residual_predicted_minus_measured_kg_per_kg_dry_sand": predicted - measured,
            "sample_x_m": x_m, "mapped_x_m": float(centres[xi]), "mapping_distance_m": distance,
            "mapped_cell_i": xi,
        }
        output.append(record)
        grouped[basis].append(record)
    metrics = []
    for basis, records in sorted(grouped.items()):
        residuals = np.asarray([item["residual_predicted_minus_measured_kg_per_kg_dry_sand"] for item in records])
        metrics.append({
            "measurement_basis": basis, "sample_count": len(records),
            "bias_predicted_minus_measured_kg_per_kg_dry_sand": float(np.mean(residuals)),
            "mean_absolute_error_kg_per_kg_dry_sand": float(np.mean(np.abs(residuals))),
            "root_mean_square_error_kg_per_kg_dry_sand": float(np.sqrt(np.mean(residuals ** 2))),
            "maximum_absolute_error_kg_per_kg_dry_sand": float(np.max(np.abs(residuals))),
        })
    metadata = {
        "format": "foundry-1d-moisture-validation-comparison", "format_version": 1,
        "residual_sign": "predicted minus measured",
        "model_time_method": "linear interpolation between saved model states; no extrapolation",
        "spatial_mapping": "nearest 1D sand-cell centre; no sub-cell interpolation",
        "maximum_mapping_distance_m": max_mapping_distance_m,
        "dry_bulk_density_kg_m3": dry_bulk_density_kg_m3,
        "aggregate_metric_weighting": "each accepted sample row contributes equally; samples are grouped by declared measurement basis",
        "basis_definitions": {
            "mobile_liquid": "model liquid inventory only divided by dry bulk density",
            "total_mobile_water": "model liquid plus vapour inventory divided by dry bulk density; bound/clay water is excluded",
        },
        "metrics": metrics,
        "limitations": [
            "This comparison does not establish model validation; use independent samples and pre-agreed acceptance criteria.",
            "Gravimetric samples may include bound water and finite sample-volume averaging, neither of which is represented by the 1D point value.",
            "Sample position, dry-basis conversion, moisture basis, timing and uncertainty must be documented.",
            "The experimental 1D model omits bound-water release, liquid migration, gas-mixture transport and kinetic effects.",
        ],
    }
    return output, metadata
