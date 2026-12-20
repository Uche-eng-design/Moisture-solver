"""Import Inspire Cast temperature histories or nodal snapshots from CSV/TXT.

The importer is deliberately file-based: Inspire Cast 2024.1 can provide point
sensor histories and solver/post-processing exports, while the exact bulk export
format depends on the Cast/HyperView workflow. The parser normalizes common
long- and wide-table exports without reading proprietary binary result files.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import math
import re
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path


@dataclass(frozen=True)
class TemperatureSample:
    time_s: float
    temperature_c: float
    series: str
    source_file: str
    entity_id: str = ""
    component: str = ""
    region: str = ""
    x_mm: float | None = None
    y_mm: float | None = None
    z_mm: float | None = None


@dataclass
class CastTemperatureData:
    samples: list[TemperatureSample] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    def grouped(self):
        groups = defaultdict(list)
        for sample in self.samples:
            groups[sample.series].append(sample)
        for values in groups.values():
            values.sort(key=lambda item: item.time_s)
        return dict(groups)

    @property
    def time_range(self):
        if not self.samples:
            return None
        values = [sample.time_s for sample in self.samples]
        return min(values), max(values)

    @property
    def temperature_range(self):
        if not self.samples:
            return None
        values = [sample.temperature_c for sample in self.samples]
        return min(values), max(values)

    @property
    def frame_count(self):
        return len({sample.time_s for sample in self.samples})


@dataclass(frozen=True)
class TemperatureCoverageAudit:
    history_count: int
    observed_time_count: int
    minimum_frames_per_history: int
    maximum_frames_per_history: int
    duplicate_history_time_rows: int
    missing_history_time_pairs: int
    histories_with_coordinates: int
    histories_without_coordinates: int


def audit_temperature_coverage(
    data: CastTemperatureData,
    *,
    expected_times_s: list[float] | tuple[float, ...] | None = None,
    time_tolerance_s: float = 1e-6,
) -> TemperatureCoverageAudit:
    """Compare histories against observed times or a user-specified time grid.

    This is an import-quality screen only: it cannot know the expected Cast
    mesh/node count. If an expected grid is supplied, samples are matched to
    the nearest expected timestamp within ``time_tolerance_s``; it does not
    establish that the requested Cast output interval was configured correctly.
    """
    if not math.isfinite(time_tolerance_s) or time_tolerance_s < 0:
        raise ValueError("Time tolerance must be finite and non-negative.")
    expected = None if expected_times_s is None else sorted(set(map(float, expected_times_s)))
    if expected is not None and (not expected or any(not math.isfinite(t) for t in expected)):
        raise ValueError("Expected timestamps must contain finite values.")
    if not data.samples:
        return TemperatureCoverageAudit(0, 0, 0, 0, 0, 0, 0, 0)
    observed_times = {sample.time_s for sample in data.samples}
    time_axis = expected if expected is not None else sorted(observed_times)
    frame_sets: dict[str, set[int | float]] = defaultdict(set)
    pair_counts: dict[tuple[str, int | float], int] = defaultdict(int)
    coordinate_flags: dict[str, bool] = {}
    for sample in data.samples:
        identity = sample.series or sample.entity_id or "Unidentified history"
        frame_sets.setdefault(identity, set())
        if expected is None:
            time_key: int | float | None = sample.time_s
        else:
            position = bisect_left(expected, sample.time_s)
            candidates = [i for i in (position - 1, position) if 0 <= i < len(expected)]
            nearest = min(candidates, key=lambda i: abs(expected[i] - sample.time_s))
            time_key = nearest if abs(expected[nearest] - sample.time_s) <= time_tolerance_s else None
        if time_key is not None:
            frame_sets[identity].add(time_key)
            pair_counts[(identity, time_key)] += 1
        coordinate_flags[identity] = coordinate_flags.get(identity, True) and all(
            value is not None for value in (sample.x_mm, sample.y_mm, sample.z_mm)
        )
    frame_counts = [len(frames) for frames in frame_sets.values()]
    duplicates = sum(count - 1 for count in pair_counts.values() if count > 1)
    expected_pairs = len(frame_sets) * len(time_axis)
    present_pairs = sum(len(frames) for frames in frame_sets.values())
    with_coordinates = sum(1 for value in coordinate_flags.values() if value)
    return TemperatureCoverageAudit(
        history_count=len(frame_sets), observed_time_count=len(time_axis),
        minimum_frames_per_history=min(frame_counts),
        maximum_frames_per_history=max(frame_counts),
        duplicate_history_time_rows=duplicates,
        missing_history_time_pairs=max(0, expected_pairs - present_pairs),
        histories_with_coordinates=with_coordinates,
        histories_without_coordinates=len(frame_sets) - with_coordinates,
    )


def collapse_cast_sensors_to_six_wall_history(
    data: CastTemperatureData,
    *,
    bounds_mm: tuple[float, float, float, float, float, float],
    tolerance_mm: float,
):
    """Average coordinate-tagged samples into uniform cavity-wall histories.

    Bounds order is xmin,xmax,ymin,ymax,zmin,zmax. Samples near an edge may
    contribute to more than one wall. Raises when any wall/time pair has no
    samples; the function never silently fills missing boundary data.
    """
    if len(bounds_mm) != 6 or any(not math.isfinite(float(v)) for v in bounds_mm):
        raise ValueError("Provide six finite cavity bounds in xmin,xmax,ymin,ymax,zmin,zmax order.")
    x0,x1,y0,y1,z0,z1 = map(float, bounds_mm)
    if not (x1>x0 and y1>y0 and z1>z0):
        raise ValueError("Each cavity maximum must exceed its minimum.")
    if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("Face tolerance must be finite and non-negative.")
    walls=("x_min_c","x_max_c","y_min_c","y_max_c","z_min_c","z_max_c")
    accum=defaultdict(list)
    times=sorted({float(s.time_s) for s in data.samples})
    if not times:
        raise ValueError("No temperature samples are loaded.")
    missing_xyz=0
    for sample in data.samples:
        if any(v is None for v in (sample.x_mm,sample.y_mm,sample.z_mm)):
            missing_xyz += 1
            continue
        x,y,z=sample.x_mm,sample.y_mm,sample.z_mm
        if not (x0-tolerance_mm <= x <= x1+tolerance_mm and y0-tolerance_mm <= y <= y1+tolerance_mm and z0-tolerance_mm <= z <= z1+tolerance_mm):
            continue
        distances=(abs(x-x0),abs(x-x1),abs(y-y0),abs(y-y1),abs(z-z0),abs(z-z1))
        in_face=(y0-tolerance_mm<=y<=y1+tolerance_mm and z0-tolerance_mm<=z<=z1+tolerance_mm,
                 y0-tolerance_mm<=y<=y1+tolerance_mm and z0-tolerance_mm<=z<=z1+tolerance_mm,
                 x0-tolerance_mm<=x<=x1+tolerance_mm and z0-tolerance_mm<=z<=z1+tolerance_mm,
                 x0-tolerance_mm<=x<=x1+tolerance_mm and z0-tolerance_mm<=z<=z1+tolerance_mm,
                 x0-tolerance_mm<=x<=x1+tolerance_mm and y0-tolerance_mm<=y<=y1+tolerance_mm,
                 x0-tolerance_mm<=x<=x1+tolerance_mm and y0-tolerance_mm<=y<=y1+tolerance_mm)
        for i,(distance,valid) in enumerate(zip(distances,in_face)):
            if valid and distance<=tolerance_mm:
                accum[(sample.time_s,i)].append(sample.temperature_c)
    missing=[(t,walls[i]) for t in times for i in range(6) if not accum.get((t,i))]
    if missing:
        preview=", ".join(f"{wall}@{time:g}s" for time,wall in missing[:8])
        suffix="…" if len(missing)>8 else ""
        raise ValueError(f"Cannot form a complete six-wall history: {len(missing)} wall/time pairs have no sensor samples ({preview}{suffix}). {missing_xyz} samples lacked XYZ coordinates.")
    values=[[sum(accum[(t,i)])/len(accum[(t,i)]) for i in range(6)] for t in times]
    return times,values,{"sample_count":len(data.samples),"samples_without_xyz":missing_xyz,"wall_samples_by_time":{walls[i]:min(len(accum[(t,i)]) for t in times) for i in range(6)}}


def _normalise_header(value):
    text = str(value or "").strip().lower()
    text = text.replace("°", " deg ").replace("º", " deg ")
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _kind(header):
    key = _normalise_header(header)
    if key in {"time", "time_s", "time_sec", "time_seconds", "simulation_time",
               "simulation_time_s", "t", "t_s", "step_time"} or key.startswith("time_"):
        return "time"
    if "temperature" in key or re.search(r"(^|_)temp($|_)", key) or key.startswith("temp_"):
        return "temperature"
    if key in {"node", "node_id", "grid", "grid_id", "entity", "entity_id", "id"}:
        return "entity"
    if key in {"sensor", "sensor_id", "point", "point_id", "callout", "callout_id", "probe"}:
        return "sensor"
    if key in {"component", "part", "part_name", "material", "material_name"}:
        return "component"
    if key in {"region", "roi", "group", "set", "set_name"}:
        return "region"
    for axis in "xyz":
        if key.startswith(axis + "coordinate") or re.search(rf"(^|_){axis}(_|$)", key):
            return axis
    return "other"


def write_sensor_grid_from_cast_template(
    template_path,
    destination,
    *,
    bounds_mm: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    spacing_mm: float,
    surface_only: bool = False,
    max_points: int = 50_000,
):
    """Write a regular volume or box-surface sensor grid from a Cast template.

    The original Cast header and preamble are preserved. Coordinate columns
    are identified by their header; units stated in the header are respected.
    Cast import acceptance still needs to be confirmed in the user's release.
    """
    source = Path(template_path)
    target = Path(destination)
    if source.resolve() == target.resolve():
        raise ValueError("Choose a new output path; the Cast-exported template will not be overwritten.")
    if not math.isfinite(spacing_mm) or spacing_mm <= 0:
        raise ValueError("Sensor spacing must be a positive finite number of millimetres.")
    if len(bounds_mm) != 3:
        raise ValueError("Provide minimum and maximum coordinates for X, Y, and Z.")
    axes = []
    for axis, pair in zip("xyz", bounds_mm):
        if len(pair) != 2:
            raise ValueError(f"Provide minimum and maximum coordinates for {axis.upper()}.")
        low, high = map(float, pair)
        if not math.isfinite(low) or not math.isfinite(high) or high <= low:
            raise ValueError(f"{axis.upper()} maximum must be finite and greater than its minimum.")
        count = int(math.floor((high - low) / spacing_mm + 1e-10)) + 1
        coords = [low + i * spacing_mm for i in range(count)]
        if high - coords[-1] > spacing_mm * 1e-8:
            coords.append(high)
        axes.append(coords)
    if surface_only:
        estimated_count = 2 * (len(axes[0]) * len(axes[1]) + len(axes[0]) * len(axes[2]) + len(axes[1]) * len(axes[2]))
        if estimated_count > max_points * 2:
            raise ValueError(f"Requested surface grid could exceed the safety limit of {max_points:,} sensors. Increase spacing or reduce the bounds.")
        points = set()
        for x in (axes[0][0], axes[0][-1]):
            points.update((x, y, z) for y in axes[1] for z in axes[2])
        for y in (axes[1][0], axes[1][-1]):
            points.update((x, y, z) for x in axes[0] for z in axes[2])
        for z in (axes[2][0], axes[2][-1]):
            points.update((x, y, z) for x in axes[0] for y in axes[1])
        points = sorted(points)
        point_count = len(points)
        if point_count > max_points:
            raise ValueError(f"Requested surface grid contains {point_count:,} sensors, above the safety limit of {max_points:,}. Increase spacing or reduce the bounds.")
    else:
        point_count = math.prod(len(axis) for axis in axes)
        if point_count > max_points:
            raise ValueError(f"Requested grid contains {point_count:,} sensors, above the safety limit of {max_points:,}. Increase spacing or reduce the bounds.")
        points = itertools.product(*axes)

    rows = _read_rows(source)
    header_row = None
    headers = None
    kinds = None
    for index, row in enumerate(rows[:40]):
        candidate_kinds = [_kind(value) for value in row]
        if all(axis in candidate_kinds for axis in "xyz"):
            header_row, headers, kinds = index, [str(v).strip() for v in row], candidate_kinds
            break
    if header_row is None:
        raise ValueError(f"{source.name}: no Cast sensor header with X, Y, and Z coordinate columns found in the first 40 rows. Export a sensor-location file from Cast and use it as the template.")
    if any(kinds.count(axis) != 1 for axis in "xyz"):
        raise ValueError("The sensor template must contain exactly one column for each of X, Y, and Z.")

    try:
        raw_text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raw_text = source.read_text(encoding="cp1252")
    try:
        dialect = csv.Sniffer().sniff(raw_text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    output_rows = rows[:header_row + 1]
    axis_indices = {axis: kinds.index(axis) for axis in "xyz"}
    axis_scales = {axis: _unit_scale(headers[axis_indices[axis]], axis) or 1.0 for axis in "xyz"}
    for number, point in enumerate(points, start=1):
        row = [""] * len(headers)
        for axis, coordinate_mm in zip("xyz", point):
            idx = axis_indices[axis]
            row[idx] = f"{coordinate_mm / axis_scales[axis]:.10g}"
        for idx, kind in enumerate(kinds):
            if kind in {"sensor", "entity"}:
                row[idx] = f"FD-{number:05d}"
        output_rows.append(row)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream, dialect=dialect)
        writer.writerows(output_rows)
    return target, point_count


def _unit_scale(header, kind):
    key = _normalise_header(header)
    if kind == "time":
        if "millisecond" in key or re.search(r"(^|_)ms($|_)", key):
            return 0.001
        if "hour" in key or re.search(r"(^|_)h($|_)", key):
            return 3600.0
        if "minute" in key or re.search(r"(^|_)min($|_)", key):
            return 60.0
        return 1.0
    if kind == "temperature":
        if "kelvin" in key or key.endswith("_k") or "_k_" in key:
            return "K"
        if "fahrenheit" in key or key.endswith("_f") or "_f_" in key or "deg_f" in key:
            return "F"
        return "C"
    if kind in {"x", "y", "z"}:
        if "cm" in key or "centimeter" in key:
            return 10.0
        if re.search(r"(^|_)m($|_)", key) or "meter" in key:
            return 1000.0
        return 1.0
    return None


def _number(value, *, row_number, column_name, source):
    try:
        return float(str(value).strip().replace("\u2212", "-"))
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{Path(source).name}, row {row_number}: '{column_name}' must be numeric; "
            f"found {value!r}."
        ) from exc


def _find_header(rows, source):
    for index, row in enumerate(rows[:40]):
        kinds = [_kind(value) for value in row]
        if "time" in kinds and "temperature" in kinds:
            return index, [str(value).strip() for value in row], kinds
    raise ValueError(
        f"{Path(source).name}: no table header containing both time and temperature "
        "columns was found. Export a CSV/TXT table with time and temperature headings."
    )


def _read_rows(path):
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1252")
    return _parse_delimited_rows(text, path.name)


def _parse_delimited_rows(text, source_label):
    if not text.strip():
        raise ValueError(f"{source_label}: file is empty.")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _metadata_at(row, headers, kinds, start_row, source, time_scale):
    values = {}
    for index, kind in enumerate(kinds):
        if index >= len(row):
            continue
        value = str(row[index]).strip()
        if not value:
            continue
        if kind in {"entity", "sensor", "component", "region"}:
            values.setdefault(kind, value)
        elif kind in {"x", "y", "z"}:
            values[kind] = _number(value, row_number=start_row, column_name=headers[index], source=source)
            values[kind] *= _unit_scale(headers[index], kind)
    if not values.get("entity") and all(axis in values for axis in "xyz"):
        values["entity"] = "xyz:" + ",".join(f"{values[axis]:.6g}" for axis in "xyz")
    return values


def _series_name(metadata, fallback):
    parts = []
    for kind, label in (("component", "Component"), ("region", "Region"),
                        ("sensor", "Sensor"), ("entity", "Node")):
        value = metadata.get(kind)
        if value:
            parts.append(f"{label} {value}")
    return " · ".join(parts) if parts else fallback


def read_temperature_file(path):
    """Read a Cast CSV/TXT temperature history or long-form nodal table."""
    path = Path(path)
    return _read_temperature_rows(_read_rows(path), source_label=path.name, source_path=str(path))


def read_temperature_text(text, *, source_label="Cast clipboard"):
    """Read a copied Cast table through the same parser used for CSV/TXT files."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Clipboard text is empty. Copy a Cast sensor/callout table including its headings first.")
    if len(text.encode("utf-8", errors="replace")) > 25 * 1024 * 1024:
        raise ValueError("Copied table exceeds the 25 MiB import limit; save it as CSV/TXT and use file import instead.")
    return _read_temperature_rows(_parse_delimited_rows(text, source_label),
                                  source_label=source_label, source_path=source_label)


def _read_temperature_rows(rows, *, source_label, source_path):
    header_row, headers, kinds = _find_header(rows, source_label)
    time_index = kinds.index("time")
    temperature_indices = [i for i, kind in enumerate(kinds) if kind == "temperature"]
    time_scale = _unit_scale(headers[time_index], "time")
    dataset = CastTemperatureData(files=[str(source_path)])
    temp_scales = {i: _unit_scale(headers[i], "temperature") for i in temperature_indices}
    for index in temperature_indices:
        header_key = _normalise_header(headers[index])
        has_explicit_units = temp_scales[index] in {"K", "F"} or any(
            token in header_key for token in ("deg_c", "celsius", "_c")
        )
        if not has_explicit_units:
            dataset.assumptions.append(
                f"{source_label}: temperature column {headers[index]!r} has no explicit units; values are interpreted as °C."
            )

    data_rows = rows[header_row + 1:]
    skipped_blank = 0
    for row_number, row in enumerate(data_rows, header_row + 2):
        if not row or not any(str(value).strip() for value in row):
            skipped_blank += 1
            continue
        if time_index >= len(row) or not str(row[time_index]).strip():
            continue
        time_s = _number(row[time_index], row_number=row_number,
                         column_name=headers[time_index], source=source_label) * time_scale
        metadata = _metadata_at(row, headers, kinds, row_number, source_label, time_scale)
        for index in temperature_indices:
            if index >= len(row) or not str(row[index]).strip():
                continue
            temp = _number(row[index], row_number=row_number,
                           column_name=headers[index], source=source_label)
            if temp_scales[index] == "K":
                temp -= 273.15
            elif temp_scales[index] == "F":
                temp = (temp - 32.0) * (5.0 / 9.0)
            if len(temperature_indices) > 1:
                # Keep each wide-table temperature heading distinct even when
                # row metadata (for example a shared region) is also present.
                series = headers[index]
            else:
                series = _series_name(metadata, "Temperature history")
            dataset.samples.append(TemperatureSample(
                time_s=time_s, temperature_c=temp, series=series,
                source_file=source_label,
                entity_id=metadata.get("sensor", metadata.get("entity", "")),
                component=metadata.get("component", ""),
                region=metadata.get("region", ""),
                x_mm=metadata.get("x"), y_mm=metadata.get("y"), z_mm=metadata.get("z"),
            ))
    if not dataset.samples:
        raise ValueError(f"{source_label}: no numeric temperature samples were found.")
    if skipped_blank:
        dataset.assumptions.append(f"{source_label}: ignored {skipped_blank} blank row(s).")
    return dataset


def read_cast_sensor_history_with_locations(history_paths, sensor_location_path) -> CastTemperatureData:
    """Join Cast point-history samples to a Cast sensor-location export.

    ``history_paths`` may be one or more CSV/TXT paths or an already-imported
    ``CastTemperatureData`` object (for example a pasted Cast callout table).
    The history table must expose a sensor/entity ID per row, or use wide
    temperature-column names containing the matching sensor ID. Coordinates
    come from the separate Cast sensor-location file, whose header must include
    exactly one X/Y/Z and at least one sensor/entity identifier column.
    """
    location_path = Path(sensor_location_path)
    if isinstance(history_paths, (str, Path)):
        history_paths = [history_paths]
    rows = _read_rows(location_path)
    header_row = None
    headers = kinds = None
    for index, row in enumerate(rows[:40]):
        candidate = [_kind(value) for value in row]
        if all(axis in candidate for axis in "xyz"):
            header_row, headers, kinds = index, [str(value).strip() for value in row], candidate
            break
    if header_row is None:
        raise ValueError(f"{location_path.name}: no sensor-location header with X, Y, and Z columns was found.")
    if any(kinds.count(axis) != 1 for axis in "xyz"):
        raise ValueError("Sensor-location file must contain exactly one X, Y, and Z column.")
    id_indices = [i for i, kind in enumerate(kinds) if kind in {"sensor", "entity"}]
    if not id_indices:
        raise ValueError("Sensor-location file needs a Sensor ID, Entity ID, or Node ID column to join histories.")
    id_index = next((i for i in id_indices if kinds[i] == "sensor"), id_indices[0])
    axis_indices = {axis: kinds.index(axis) for axis in "xyz"}
    scales = {axis: _unit_scale(headers[axis_indices[axis]], axis) or 1.0 for axis in "xyz"}
    locations = {}
    for row_number, row in enumerate(rows[header_row + 1:], header_row + 2):
        if not row or not any(str(value).strip() for value in row):
            continue
        if id_index >= len(row) or not str(row[id_index]).strip():
            raise ValueError(f"{location_path.name}, row {row_number}: sensor/entity ID is blank.")
        identifier = str(row[id_index]).strip()
        key = identifier.casefold()
        if key in locations:
            raise ValueError(f"{location_path.name}: duplicate sensor/entity ID {identifier!r}.")
        coords = []
        for axis in "xyz":
            idx = axis_indices[axis]
            if idx >= len(row):
                raise ValueError(f"{location_path.name}, row {row_number}: missing {axis.upper()} coordinate.")
            coord = _number(row[idx], row_number=row_number, column_name=headers[idx], source=str(location_path)) * scales[axis]
            if not math.isfinite(coord):
                raise ValueError(f"{location_path.name}, row {row_number}: coordinates must be finite.")
            coords.append(coord)
        locations[key] = (identifier, tuple(coords))
    if not locations:
        raise ValueError(f"{location_path.name}: no sensor locations were found after the header.")

    dataset = (history_paths if isinstance(history_paths, CastTemperatureData)
               else read_temperature_files(history_paths))
    joined = []
    unmatched = set()
    matched_ids = set()
    series_name_matches = 0
    coordinate_rows_joined = 0
    series_lookup_cache = {}
    for sample in dataset.samples:
        identifier = sample.entity_id.strip()
        if identifier.casefold() not in locations:
            series = sample.series.casefold()
            if series not in series_lookup_cache:
                series_lookup_cache[series] = [key for key in locations if key in series]
            matches = series_lookup_cache[series]
            if len(matches) == 1:
                identifier = locations[matches[0]][0]
                series_name_matches += 1
            elif len(locations) == 1 and not identifier:
                identifier = next(iter(locations.values()))[0]
            else:
                unmatched.add(identifier or sample.series)
                continue
        canonical_id, (x_mm, y_mm, z_mm) = locations[identifier.casefold()]
        matched_ids.add(canonical_id)
        if sample.x_mm is None or sample.y_mm is None or sample.z_mm is None:
            coordinate_rows_joined += 1
        joined.append(replace(sample, entity_id=canonical_id,
                              x_mm=sample.x_mm if sample.x_mm is not None else x_mm,
                              y_mm=sample.y_mm if sample.y_mm is not None else y_mm,
                              z_mm=sample.z_mm if sample.z_mm is not None else z_mm))
    if unmatched:
        preview = ", ".join(sorted(unmatched)[:8])
        raise ValueError(f"Could not match {len(unmatched)} sensor history ID/series value(s) to the Cast location file: {preview}. Ensure copied/exported headers contain the same sensor IDs.")
    if not joined:
        raise ValueError("No history samples could be joined to Cast sensor locations.")
    dataset.samples = joined
    dataset.files.append(str(location_path))
    dataset.assumptions.append(
        f"Sensor history joined to {len(matched_ids)} Cast location ID(s); {series_name_matches} sample row(s) matched by a wide-table series name and {coordinate_rows_joined} row(s) received one or more location coordinates. Existing sample coordinates were retained. Confirm ID correspondence, coordinate units, and that both files belong to the same Cast run before spatial use.")
    return dataset


def read_temperature_files(paths):
    """Combine one or more exported result tables into a canonical dataset."""
    combined = CastTemperatureData()
    errors = []
    for path in paths:
        try:
            current = read_temperature_file(path)
        except (OSError, ValueError, csv.Error) as exc:
            errors.append(str(exc))
            continue
        combined.samples.extend(current.samples)
        combined.files.extend(current.files)
        combined.assumptions.extend(current.assumptions)
    if not combined.samples:
        detail = "\n".join(errors) if errors else "No files were selected."
        raise ValueError(detail)
    if errors:
        combined.assumptions.append("Some selected files were skipped: " + " | ".join(errors))
    return combined


def read_hyperview_temperature_export(
    path,
    *,
    temperature_unit: str,
    coordinate_unit: str,
    time_unit: str | None = None,
    time_mapping: dict[str, float] | None = None,
    subcase_id: str | None = None,
):
    """Import the generated raw HyperView all-node CSV into CastTemperatureData.

    HyperView result labels are never assumed to be physical seconds: callers
    must give a label unit or an explicit ``subcase_id::simulation_id`` map.
    """
    source = Path(path)
    temp_unit = str(temperature_unit).strip().upper()
    coord_unit = str(coordinate_unit).strip().lower()
    if temp_unit not in {"C", "K", "F"}:
        raise ValueError("Temperature unit must be C, K, or F.")
    coordinate_scales_mm = {"m": 1000.0, "cm": 10.0, "mm": 1.0}
    if coord_unit not in coordinate_scales_mm:
        raise ValueError("Coordinate unit must be m, cm, or mm.")
    time_scales = {"s": 1.0, "ms": 1e-3, "min": 60.0, "h": 3600.0}
    if time_mapping is None and time_unit not in time_scales:
        raise ValueError("Provide an explicit time unit (s, ms, min, h) or a physical time map.")
    required = ("subcase_id", "simulation_id", "simulation_label_raw", "node_id",
                "contour_value_raw", "x_raw", "y_raw", "z_raw")
    component_columns = ("component_id_raw", "component_pool_raw", "component_name_raw")

    def parse_encoding(encoding):
        def component_text(value):
            text = str(value or "").strip()
            return "" if text.lower() in {"none", "nan", "<none>"} else text

        with source.open(newline="", encoding=encoding) as stream:
            reader = csv.DictReader(stream)
            headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
            missing = [name for name in required if name not in headers]
            if missing:
                raise ValueError("HyperView export is missing required columns: " + ", ".join(missing))
            present_component_columns = [name for name in component_columns if name in headers]
            if present_component_columns and len(present_component_columns) != len(component_columns):
                raise ValueError("HyperView export has partial component metadata; component ID, pool, and name columns must be present together.")
            subcases = set()
            result_type_header = headers.get("result_type")
            result_types = set()
            for row in reader:
                value = str(row[headers["subcase_id"]]).strip()
                if value:
                    subcases.add(value)
                if result_type_header:
                    result_type = str(row.get(result_type_header, "")).strip()
                    if result_type:
                        result_types.add(result_type.casefold())
            if result_type_header and result_types not in ({"temperature"}, {"mold temperature"}):
                found = ", ".join(sorted(result_types)) if result_types else "no result type tags"
                raise ValueError(
                    "Cast Data thermal import requires rows tagged only as Temperature or only as Mold Temperature; found: " + found
                )
        if not subcases:
            raise ValueError("HyperView export has no subcase_id values.")
        if subcase_id is None:
            if len(subcases) > 1:
                raise ValueError("HyperView export contains multiple subcases; select one of: " + ", ".join(sorted(subcases)))
            selected_subcase = next(iter(subcases))
        else:
            selected_subcase = str(subcase_id).strip()
            if selected_subcase not in subcases:
                raise ValueError(f"Subcase {selected_subcase!r} is not present. Available IDs: " + ", ".join(sorted(subcases)))

        dataset = CastTemperatureData(files=[str(source)])
        frame_count = 0
        previous_frame_key = None
        previous_frame_time = None
        previous_frame_label = None
        current_nodes = set()
        reference_nodes = None
        closed_frames = set()
        node_coordinates = {}
        has_component_metadata = all(name in headers for name in component_columns)

        def finish_frame(key):
            nonlocal reference_nodes, frame_count, previous_frame_time
            if key is None:
                return
            if reference_nodes is None:
                reference_nodes = current_nodes.copy()
            elif current_nodes != reference_nodes:
                raise ValueError(f"Node coverage differs in frame {key!r}: {len(reference_nodes - current_nodes)} missing and {len(current_nodes - reference_nodes)} unexpected nodes.")
            frame_count += 1

        with source.open(newline="", encoding=encoding) as stream:
            reader = csv.DictReader(stream)
            headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
            for line_number, row in enumerate(reader, start=2):
                row_subcase = str(row[headers["subcase_id"]]).strip()
                if row_subcase != selected_subcase:
                    continue
                simulation_id = str(row[headers["simulation_id"]]).strip()
                node_id = str(row[headers["node_id"]]).strip()
                label = str(row[headers["simulation_label_raw"]]).strip()
                if not simulation_id or not node_id or not label:
                    raise ValueError(f"{source.name}, row {line_number}: subcase, simulation ID, label and node ID cannot be blank.")
                key = f"{row_subcase}::{simulation_id}"
                try:
                    if time_mapping is None:
                        time_s = float(label) * time_scales[time_unit]
                    elif key in time_mapping:
                        time_s = float(time_mapping[key])
                    elif simulation_id in time_mapping and len(subcases) == 1:
                        time_s = float(time_mapping[simulation_id])
                    else:
                        raise KeyError(f"No physical time was supplied for {key!r}.")
                    raw_temp = float(row[headers["contour_value_raw"]])
                    xyz = tuple(float(row[headers[axis + "_raw"]]) * coordinate_scales_mm[coord_unit] for axis in "xyz")
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise ValueError(f"{source.name}, row {line_number}: invalid time, temperature or nodal coordinate: {exc}") from exc
                if not all(math.isfinite(value) for value in (time_s, raw_temp, *xyz)):
                    raise ValueError(f"{source.name}, row {line_number}: non-finite time, temperature or coordinates are not allowed.")
                temperature_c = (raw_temp - 273.15 if temp_unit == "K" else
                                  (raw_temp - 32.0) * 5.0 / 9.0 if temp_unit == "F" else raw_temp)
                if temperature_c < -273.15:
                    raise ValueError(f"{source.name}, row {line_number}: temperature is below absolute zero.")
                if has_component_metadata:
                    component_id = component_text(row[headers["component_id_raw"]])
                    component_pool = component_text(row[headers["component_pool_raw"]])
                    component_name = component_text(row[headers["component_name_raw"]])
                else:
                    component_id = component_pool = component_name = ""
                node_pool_header = headers.get("node_pool_raw")
                node_pool = component_text(row.get(node_pool_header, "")) if node_pool_header else ""
                node_key = ("|".join((node_pool, component_pool, component_id, component_name, node_id))
                            if any((node_pool, component_pool, component_id, component_name)) else node_id)
                if key != previous_frame_key:
                    finish_frame(previous_frame_key)
                    if key in closed_frames:
                        raise ValueError(f"{source.name}, row {line_number}: frame {key!r} reappears after a later frame; export rows must be grouped by simulation step.")
                    if previous_frame_key is not None:
                        closed_frames.add(previous_frame_key)
                        if time_s <= previous_frame_time:
                            raise ValueError("Mapped physical times must increase strictly in the selected subcase's frame order.")
                    previous_frame_key = key
                    previous_frame_time = time_s
                    previous_frame_label = label
                    current_nodes = set()
                elif time_s != previous_frame_time or label != previous_frame_label:
                    raise ValueError(f"{source.name}, row {line_number}: time or simulation label changes within frame {key!r}.")
                if node_key in current_nodes:
                    raise ValueError(f"{source.name}, row {line_number}: duplicate node/part identity {node_key!r} in frame {key!r}.")
                current_nodes.add(node_key)
                previous_xyz = node_coordinates.setdefault(node_key, xyz)
                if any(abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b)) for a, b in zip(xyz, previous_xyz)):
                    raise ValueError(f"{source.name}, row {line_number}: coordinates for node/part identity {node_key!r} change between frames.")
                part_label = component_name or component_id or component_pool
                series = f"Subcase {selected_subcase} · " + (f"Part {part_label} · " if part_label else "") + f"Node {node_id}"
                component_label = "HyperView nodal contour"
                if has_component_metadata:
                    component_label += f" · component ID={component_id or 'unknown'} · pool={component_pool or 'unknown'}"
                dataset.samples.append(TemperatureSample(
                    time_s=time_s, temperature_c=temperature_c, series=series,
                    source_file=source.name, entity_id=node_key, component=component_label, region=component_name,
                    x_mm=xyz[0], y_mm=xyz[1], z_mm=xyz[2]))
        finish_frame(previous_frame_key)
        if frame_count < 2:
            raise ValueError("At least two simulation frames are required for a nodal temperature history.")
        if not dataset.samples:
            raise ValueError(f"{source.name}: no nodal samples were found in the selected subcase.")
        time_method = (f"raw simulation labels converted from {time_unit}" if time_mapping is None
                       else "explicit subcase/simulation physical-time map")
        dataset.assumptions.extend((
            f"Imported HyperView subcase {selected_subcase}; temperature unit={temp_unit}; coordinate unit={coord_unit}; time method={time_method}.",
            "Component ID, pool and name are retained when present; node identity then includes component metadata to prevent collisions across parts. This records HyperView component labels but does not prove which component is the mould.",
            "Generated HyperView nodal export requires full node/frame coverage checks; import checks only the selected subcase and cannot establish expected Cast mesh coverage or part completeness.",
        ))
        if not result_type_header:
            dataset.assumptions.append(
                "Legacy HyperView CSV had no result_type tag; the UI required manual confirmation that the displayed HyperView contour was Temperature or Mold Temperature."
            )
        return dataset

    try:
        return parse_encoding("utf-8-sig")
    except UnicodeDecodeError:
        return parse_encoding("cp1252")


def read_hyperview_time_mapping_csv(path):
    """Read an explicit physical time map keyed by subcase and simulation ID."""
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = source.read_text(encoding="cp1252")
    with io.StringIO(text, newline="") as stream:
        reader = csv.DictReader(stream)
        headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        required = ("subcase_id", "simulation_id", "time_s")
        missing = [name for name in required if name not in headers]
        if missing:
            raise ValueError("Time-map CSV requires columns: " + ", ".join(required))
        output = {}
        frame_times = defaultdict(list)
        for line_number, row in enumerate(reader, start=2):
            subcase = str(row[headers["subcase_id"]]).strip()
            simulation = str(row[headers["simulation_id"]]).strip()
            try:
                time_s = float(row[headers["time_s"]])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{source.name}, row {line_number}: time_s must be numeric.") from exc
            if not subcase or not simulation or not math.isfinite(time_s):
                raise ValueError(f"{source.name}, row {line_number}: subcase_id and simulation_id cannot be blank and time_s must be finite.")
            key = f"{subcase}::{simulation}"
            if key in output:
                raise ValueError(f"{source.name}, row {line_number}: duplicate frame key {key!r}.")
            output[key] = time_s
            frame_times[subcase].append(time_s)
    if not output:
        raise ValueError("Time-map CSV has no data rows.")
    for subcase, values in frame_times.items():
        if any(b <= a for a, b in zip(values, values[1:])):
            raise ValueError(f"Time-map times for subcase {subcase!r} must increase in file order.")
    return output


def inspect_cast_run_folder(folder, *, max_files: int = 25_000) -> dict:
    """Inventory a Cast run folder without modifying or decoding its files.

    Text files are sampled for a header row containing time and temperature
    columns. Binary result files are identified by extension and size only;
    this function deliberately does not claim to extract their fields.
    """
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Run folder does not exist or is not a directory: {root}")
    if not isinstance(max_files, int) or max_files < 1:
        raise ValueError("max_files must be a positive integer.")

    candidates = []
    extensions = defaultdict(int)
    total_bytes = 0
    scanned = 0
    truncated = False
    text_extensions = {".csv", ".txt", ".dat", ".out", ".log"}
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if scanned >= max_files:
            truncated = True
            break
        scanned += 1
        try:
            size = path.stat().st_size
        except OSError:
            continue
        suffix = path.suffix.lower() or "[no extension]"
        extensions[suffix] += 1
        total_bytes += size
        if suffix not in text_extensions or size <= 0:
            continue
        try:
            with path.open("rb") as stream:
                sample = stream.read(min(size, 128 * 1024))
            try:
                text = sample.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = sample.decode("cp1252", errors="replace")
            try:
                dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            rows = list(itertools.islice(csv.reader(io.StringIO(text), dialect), 40))
            header = None
            for row_index, row in enumerate(rows):
                kinds = [_kind(value) for value in row]
                if "time" in kinds and "temperature" in kinds:
                    header = {"row_1based": row_index + 1, "columns": [str(v).strip() for v in row]}
                    break
            if header:
                candidates.append({
                    "relative_path": path.relative_to(root).as_posix(),
                    "size_bytes": size,
                    "candidate_header": header,
                    "note": "Header resembles a temperature history/table; inspect manually before importing.",
                })
        except (OSError, csv.Error, ValueError):
            continue

    return {
        "format": "cast-run-folder-inventory",
        "format_version": 1,
        "root": str(root),
        "files_scanned": scanned,
        "scan_limit": max_files,
        "truncated": truncated,
        "total_file_size_bytes": total_bytes,
        "extension_counts": dict(sorted(extensions.items())),
        "temperature_table_candidates": candidates,
        "limitations": [
            "This is a file inventory, not a result extractor.",
            "Candidate headers are heuristic and do not confirm Cast provenance, units, result stage, or time coverage.",
            "Binary result files are listed by extension and size only; proprietary formats are not decoded.",
            "No file content is modified and no solver process is started.",
        ],
    }


def write_cast_run_inventory_json(inventory: dict, destination) -> Path:
    """Write an inspection inventory as UTF-8 JSON."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(inventory, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def write_normalized_csv(dataset, destination):
    """Write a stable long-form CSV for later physics-model ingestion."""
    headers = ("time_s", "temperature_C", "series", "entity_id", "component",
               "region", "x_mm", "y_mm", "z_mm", "source_file")
    with open(destination, "w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        for sample in sorted(dataset.samples, key=lambda item: (item.time_s, item.series)):
            writer.writerow({
                "time_s": f"{sample.time_s:.12g}",
                "temperature_C": f"{sample.temperature_c:.12g}",
                "series": sample.series,
                "entity_id": sample.entity_id,
                "component": sample.component,
                "region": sample.region,
                "x_mm": "" if sample.x_mm is None else f"{sample.x_mm:.12g}",
                "y_mm": "" if sample.y_mm is None else f"{sample.y_mm:.12g}",
                "z_mm": "" if sample.z_mm is None else f"{sample.z_mm:.12g}",
                "source_file": sample.source_file,
            })
