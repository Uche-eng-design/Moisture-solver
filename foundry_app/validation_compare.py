"""Compare moisture-model point temperatures with measured sensor histories."""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from pathlib import Path

import numpy as np


def read_thermocouple_csv(path: str | Path, *, dimensions: int) -> list[dict]:
    """Read explicit-unit sensor data: time_s, temperature_c and x[_m]/xyz[_m]."""
    if dimensions not in (1, 3):
        raise ValueError("Validation data must target a 1D or 3D moisture model.")
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1252")
    with io.StringIO(text, newline="") as stream:
        reader = csv.DictReader(stream)
        fields = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        coordinates = ("x_m",) if dimensions == 1 else ("x_m", "y_m", "z_m")
        required = ("time_s", "temperature_c", *coordinates)
        missing = [key for key in required if key not in fields]
        if missing:
            raise ValueError("Thermocouple CSV is missing explicit-unit columns: " + ", ".join(missing))
        id_field = next((fields[key] for key in ("sensor_id", "sensor", "thermocouple_id") if key in fields), None)
        observations = []
        for row_number, row in enumerate(reader, start=2):
            if not row or all(value is None or not str(value).strip() for value in row.values()):
                continue
            try:
                values = {key: float(row[fields[key]]) for key in required}
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f"{path.name}, row {row_number}: time, temperature, and coordinates must be numeric.") from exc
            if any(not math.isfinite(value) for value in values.values()):
                raise ValueError(f"{path.name}, row {row_number}: all values must be finite.")
            if values["temperature_c"] < -273.15:
                raise ValueError(f"{path.name}, row {row_number}: temperature is below absolute zero.")
            sensor = str(row.get(id_field, "") if id_field else "Sensor 1").strip() or "Sensor 1"
            observations.append({"sensor_id": sensor, **values})
    if not observations:
        raise ValueError(f"{path.name}: no measurement rows found.")
    return observations


def _validate_sensor_tracks(observations, coordinate_names, model_times):
    tracks = defaultdict(list)
    positions = {}
    seen = set()
    for row in observations:
        sensor = row["sensor_id"]
        position = tuple(float(row[key]) for key in coordinate_names)
        previous = positions.setdefault(sensor, position)
        if any(abs(a - b) > 1e-9 for a, b in zip(position, previous)):
            raise ValueError(f"Sensor {sensor!r} has changing coordinates; this comparison requires stationary thermocouples.")
        time_s = float(row["time_s"])
        key = (sensor, time_s)
        if key in seen:
            raise ValueError(f"Sensor {sensor!r} has duplicate measurements at {time_s:g} s.")
        seen.add(key)
        if time_s < model_times[0] or time_s > model_times[-1]:
            raise ValueError(f"Sensor {sensor!r} measurement at {time_s:g} s is outside model output range {model_times[0]:g}–{model_times[-1]:g} s.")
        tracks[sensor].append(row)
    for sensor_rows in tracks.values():
        sensor_rows.sort(key=lambda row: row["time_s"])
    return tracks, positions


def _metrics(rows, group_name):
    residuals = np.asarray([row["residual_predicted_minus_measured_c"] for row in rows], dtype=float)
    measured = np.asarray([row["measured_temperature_c"] for row in rows], dtype=float)
    predicted = np.asarray([row["predicted_temperature_c"] for row in rows], dtype=float)
    times = np.asarray([row["time_s"] for row in rows], dtype=float)
    metrics = {
        "sensor_id": group_name,
        "sample_count": int(len(rows)),
        "bias_predicted_minus_measured_c": float(np.mean(residuals)),
        "mean_absolute_error_c": float(np.mean(np.abs(residuals))),
        "root_mean_square_error_c": float(np.sqrt(np.mean(residuals ** 2))),
        "maximum_absolute_error_c": float(np.max(np.abs(residuals))),
    }
    if group_name == "ALL":
        metrics.update({key: None for key in (
            "measured_peak_temperature_c", "measured_peak_time_s",
            "predicted_peak_temperature_at_measurement_times_c",
            "predicted_peak_time_at_measurement_times_s",
            "peak_temperature_error_predicted_minus_measured_c", "peak_time_error_s",
        )})
    else:
        measured_peak = int(np.argmax(measured))
        predicted_peak = int(np.argmax(predicted))
        metrics.update({
            "measured_peak_temperature_c": float(measured[measured_peak]),
            "measured_peak_time_s": float(times[measured_peak]),
            "predicted_peak_temperature_at_measurement_times_c": float(predicted[predicted_peak]),
            "predicted_peak_time_at_measurement_times_s": float(times[predicted_peak]),
            "peak_temperature_error_predicted_minus_measured_c": float(predicted[predicted_peak] - measured[measured_peak]),
            "peak_time_error_s": float(times[predicted_peak] - times[measured_peak]),
        })
    return metrics


def _finish_comparison(rows, mapping, model_type):
    by_sensor = defaultdict(list)
    for row in rows:
        by_sensor[row["sensor_id"]].append(row)
    metrics = [_metrics(values, sensor) for sensor, values in sorted(by_sensor.items())]
    metrics.append(_metrics(rows, "ALL"))
    metadata = {
        "format": "foundry-temperature-validation-comparison",
        "format_version": 1,
        "model_type": model_type,
        "residual_sign": "predicted minus measured",
        "time_method": "linear interpolation between model output times; no extrapolation",
        "peak_method": "peak selected only among measured sample times, so sparse sampling may miss the true peak",
        "aggregate_metric_weighting": "Each observation row has equal weight; sensors with more time samples contribute more to aggregate residual metrics.",
        "spatial_mapping": mapping,
        "metrics": metrics,
        "limitations": [
            "This is a comparison report, not proof that the model is validated.",
            "Predictions are sampled at nearest cell centres; sub-cell gradients and sensor-position uncertainty are not represented.",
            "Measurement coordinates and units must be correct, and each sensor must be stationary.",
            "The experimental moisture solvers use simplified physics; good temperature agreement alone does not validate moisture or vented-steam predictions.",
        ],
    }
    return rows, metadata


def compare_1d_temperatures(result, observations, *, max_mapping_distance_m: float):
    """Compare measured x_m tracks to nearest 1D sand-cell centres."""
    if not math.isfinite(max_mapping_distance_m) or max_mapping_distance_m < 0:
        raise ValueError("Maximum sensor-to-cell-centre distance must be finite and non-negative.")
    model_times = np.asarray(sorted({float(row.time_s) for row in result.samples}), dtype=float)
    tracks, positions = _validate_sensor_tracks(observations, ("x_m",), model_times)
    centers = np.asarray(sorted({float(sample.x_m) for sample in result.samples}), dtype=float)
    if centers.size == 0:
        raise ValueError("The 1D model result contains no cell centres.")
    history_by_time = defaultdict(dict)
    for sample in result.samples:
        index = int(np.argmin(np.abs(centers - sample.x_m)))
        history_by_time[float(sample.time_s)][index] = float(sample.temperature_c)
    mapped = {}
    for sensor, (x_m,) in positions.items():
        if x_m < 0 or x_m > centers[-1] + result.cell_width_m / 2:
            raise ValueError(f"Sensor {sensor!r} coordinate is outside the 1D model domain.")
        idx = int(np.argmin(np.abs(centers - x_m)))
        distance = float(abs(centers[idx] - x_m))
        if distance > max_mapping_distance_m:
            raise ValueError(f"Sensor {sensor!r} is {distance:g} m from its nearest cell centre, beyond the {max_mapping_distance_m:g} m limit.")
        mapped[sensor] = {"cell_index": idx, "x_m": float(centers[idx]), "distance_m": distance}
    rows = []
    for sensor, sensor_rows in tracks.items():
        idx = mapped[sensor]["cell_index"]
        predicted_series = np.asarray([history_by_time[time][idx] for time in model_times])
        for observation in sensor_rows:
            predicted = float(np.interp(observation["time_s"], model_times, predicted_series))
            rows.append({"sensor_id": sensor, "time_s": observation["time_s"],
                         "measured_temperature_c": observation["temperature_c"],
                         "predicted_temperature_c": predicted,
                         "residual_predicted_minus_measured_c": predicted - observation["temperature_c"],
                         "mapped_x_m": mapped[sensor]["x_m"],
                         "mapping_distance_m": mapped[sensor]["distance_m"],
                         "mapped_cell_i": mapped[sensor]["cell_index"]})
    return _finish_comparison(rows, mapped, "1D planar column")


def compare_3d_temperatures(result, observations, *, max_mapping_distance_m: float):
    """Compare measured XYZ tracks to nearest sand-cell centres."""
    if not math.isfinite(max_mapping_distance_m) or max_mapping_distance_m < 0:
        raise ValueError("Maximum sensor-to-cell-centre distance must be finite and non-negative.")
    model_times = np.asarray(result.times_s, dtype=float)
    tracks, positions = _validate_sensor_tracks(observations, ("x_m", "y_m", "z_m"), model_times)
    nz, ny, nx = result.grid_shape
    dx, dy, dz = (result.lengths_m[0] / nx, result.lengths_m[1] / ny, result.lengths_m[2] / nz)
    sand_indices = np.argwhere(result.sand_mask)
    if sand_indices.size == 0:
        raise ValueError("The model result has no sand cells to compare.")
    centers_xyz = np.column_stack(((sand_indices[:, 2] + 0.5) * dx,
                                   (sand_indices[:, 1] + 0.5) * dy,
                                   (sand_indices[:, 0] + 0.5) * dz))
    mapped = {}
    for sensor, position in positions.items():
        point = np.asarray(position, dtype=float)
        if np.any(point < 0) or point[0] > result.lengths_m[0] or point[1] > result.lengths_m[1] or point[2] > result.lengths_m[2]:
            raise ValueError(f"Sensor {sensor!r} coordinate is outside the model block.")
        if result.config.cavity_bounds_m is not None:
            x0, x1, y0, y1, z0, z1 = result.config.cavity_bounds_m
            if x0 < point[0] < x1 and y0 < point[1] < y1 and z0 < point[2] < z1:
                raise ValueError(f"Sensor {sensor!r} lies inside the modeled casting cavity, not in a sand cell.")
        distances = np.linalg.norm(centers_xyz - point, axis=1)
        local = int(np.argmin(distances))
        distance = float(distances[local])
        if distance > max_mapping_distance_m:
            raise ValueError(f"Sensor {sensor!r} is {distance:g} m from the nearest sand-cell centre, beyond the {max_mapping_distance_m:g} m limit.")
        k, j, i = map(int, sand_indices[local])
        mapped[sensor] = {"cell_i": i, "cell_j": j, "cell_k": k,
                          "x_m": float(centers_xyz[local, 0]), "y_m": float(centers_xyz[local, 1]),
                          "z_m": float(centers_xyz[local, 2]), "distance_m": distance}
    rows = []
    for sensor, sensor_rows in tracks.items():
        cell = mapped[sensor]
        predicted_series = result.temperature_c[:, cell["cell_k"], cell["cell_j"], cell["cell_i"]]
        for observation in sensor_rows:
            predicted = float(np.interp(observation["time_s"], model_times, predicted_series))
            rows.append({"sensor_id": sensor, "time_s": observation["time_s"],
                         "measured_temperature_c": observation["temperature_c"],
                         "predicted_temperature_c": predicted,
                         "residual_predicted_minus_measured_c": predicted - observation["temperature_c"],
                         "mapped_x_m": cell["x_m"], "mapped_y_m": cell["y_m"], "mapped_z_m": cell["z_m"],
                         "mapping_distance_m": cell["distance_m"],
                         "mapped_cell_i": cell["cell_i"], "mapped_cell_j": cell["cell_j"], "mapped_cell_k": cell["cell_k"]})
    return _finish_comparison(rows, mapped, "3D Cartesian green-sand grid")
