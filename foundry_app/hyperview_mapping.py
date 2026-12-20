"""Map HyperView nodal scalar histories onto the prototype 3D hot-face grid."""

from __future__ import annotations

from dataclasses import dataclass
import csv
import math
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy.spatial import cKDTree


@dataclass(frozen=True)
class MappedFaceHistory:
    times_s: tuple[float, ...]
    temperatures_c: np.ndarray  # (time, z cell, y cell), suitable for x-min
    source_node_count: int
    max_nearest_node_distance_m: float
    source_file: str
    mapping_note: str
    source_part_identity: tuple[str, str, str] | None = None


@dataclass(frozen=True)
class MappedCavityWallHistory:
    times_s: tuple[float, ...]
    wall_temperatures_c: dict[str, np.ndarray]
    source_node_counts: dict[str, int]
    maximum_nearest_node_distance_m: dict[str, float]
    source_file: str
    mapping_note: str
    source_part_identity: tuple[str, str, str] | None = None


@dataclass(frozen=True)
class _HyperViewFieldData:
    records: list[tuple[float, float, float, float, float, str, str, str, tuple[str, str, str] | None]]
    simulation_order: list[str]
    simulation_times: dict[str, float]
    frame_labels: dict[str, str]
    subcase_id: str | None
    discovered_subcases: set[str]
    part_identity: tuple[str, str, str] | None


_TIME_FACTORS = {"s": 1.0, "ms": 1e-3, "min": 60.0, "h": 3600.0}
_LENGTH_FACTORS = {"m": 1.0, "cm": 1e-2, "mm": 1e-3}


def list_hyperview_part_identities(csv_path: str | Path, *, subcase_id: str | None = None) -> list[tuple[str, str, str]]:
    """List component ID/pool/name tuples found in one HyperView subcase."""
    columns = ("component_id_raw", "component_pool_raw", "component_name_raw")

    def clean(value):
        text = str(value or "").strip()
        return "" if text.casefold() in {"none", "nan", "<none>"} else text

    with Path(csv_path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        present = [name for name in columns if name in headers]
        if present and len(present) != len(columns):
            raise ValueError("HyperView export has partial component metadata; ID, pool, and name must be present together.")
        if not present:
            return []
        subcase_header = headers.get("subcase_id")
        identities = set()
        saw_missing = False
        for row in reader:
            if subcase_id is not None and subcase_header and str(row[subcase_header]).strip() != str(subcase_id):
                continue
            identity = tuple(clean(row[headers[column]]) for column in columns)
            if any(identity):
                identities.add(identity)
            else:
                saw_missing = True
        if identities and saw_missing:
            raise ValueError("Component identity is missing for some nodes; cannot safely select a mould part.")
        return sorted(identities)


def write_simulation_time_map_template(csv_path: str | Path, destination: str | Path) -> Path:
    """Write a blank physical-time map template from a HyperView export."""
    source = Path(csv_path)
    target = Path(destination)
    ids: dict[tuple[str, str], str] = {}
    with source.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        if not {"simulation_id", "simulation_label_raw"} <= set(headers):
            raise ValueError("HyperView CSV needs simulation_id and simulation_label_raw columns.")
        subcase_header = headers.get("subcase_id")
        subcase_label_header = headers.get("subcase_label_raw")
        for row in reader:
            sim_id = str(row[headers["simulation_id"]]).strip()
            label = str(row[headers["simulation_label_raw"]]).strip()
            subcase_id = str(row[subcase_header]).strip() if subcase_header else ""
            subcase_label = str(row[subcase_label_header]).strip() if subcase_label_header else ""
            if sim_id:
                ids.setdefault((subcase_id, sim_id), f"{subcase_label} | {label}".strip(" |"))
    if len(ids) < 2:
        raise ValueError("At least two unique simulation IDs are required to make a time-map template.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["subcase_id", "subcase_label_and_simulation_label_raw", "simulation_id", "time_s"])
        for (subcase_id, sim_id), label in ids.items():
            writer.writerow([subcase_id, label, sim_id, ""])
    return target


def _read_hyperview_field(csv_path, *, time_unit, time_mapping, subcase_id, source_part_identity=None):
    """Read and validate a raw nodal export once for one or more plane maps."""
    path = Path(csv_path)
    if time_mapping is None and time_unit not in _TIME_FACTORS:
        raise ValueError("Time unit must be s, ms, min, or h when no explicit time map is supplied.")
    required = {"simulation_id", "simulation_label_raw", "node_id", "contour_value_raw",
                "x_raw", "y_raw", "z_raw"}
    component_columns = ("component_id_raw", "component_pool_raw", "component_name_raw")
    records = []
    simulation_order = []
    simulation_times = {}
    frame_node_coordinates = {}
    node_reference_coordinates = {}
    frame_labels = {}
    part_identities = set()
    saw_identified_node = False
    saw_unidentified_node = False

    def component_text(value):
        text = str(value or "").strip()
        return "" if text.lower() in {"none", "nan", "<none>"} else text

    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        normalized = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        missing = required - set(normalized)
        if missing:
            raise ValueError("This is not the generated HyperView nodal CSV; missing columns: " + ", ".join(sorted(missing)))
        result_type_header = normalized.get("result_type")
        if result_type_header:
            result_types = set()
            for row in reader:
                value = str(row.get(result_type_header, "")).strip()
                if value:
                    result_types.add(value.casefold())
            if result_types not in ({"temperature"}, {"mold temperature"}):
                raise ValueError(
                    "Thermal mapping requires a CSV tagged only as Temperature or only as Mold Temperature; found: "
                    + (", ".join(sorted(result_types)) if result_types else "no result type tags")
                )
            stream.seek(0)
            reader = csv.DictReader(stream)
            normalized = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        present_component_columns = [name for name in component_columns if name in normalized]
        if present_component_columns and len(present_component_columns) != len(component_columns):
            raise ValueError("HyperView export has partial component metadata; component ID, pool, and name columns must be present together.")
        has_component_metadata = len(present_component_columns) == len(component_columns)
        subcase_header = normalized.get("subcase_id")
        discovered_subcases = set()
        if subcase_header:
            for row in reader:
                value = str(row[subcase_header]).strip()
                if value:
                    discovered_subcases.add(value)
            stream.seek(0)
            reader = csv.DictReader(stream)
            normalized = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        if len(discovered_subcases) > 1 and subcase_id is None:
            raise ValueError("This export contains multiple result subcases. Select one subcase before mapping.")
        if subcase_id is None and discovered_subcases:
            subcase_id = next(iter(discovered_subcases))
        if subcase_id is not None and discovered_subcases and str(subcase_id) not in discovered_subcases:
            raise ValueError(f"Subcase {subcase_id!r} is not present in this export.")
        for line_number, row in enumerate(reader, start=2):
            try:
                simulation_id = str(row[normalized["simulation_id"]]).strip()
                row_subcase = str(row[subcase_header]).strip() if subcase_header else ""
                if subcase_id is not None and row_subcase != str(subcase_id):
                    continue
                frame_key = f"{row_subcase}::{simulation_id}"
                if time_mapping is None:
                    time_s = float(row[normalized["simulation_label_raw"]]) * _TIME_FACTORS[time_unit]
                elif frame_key in time_mapping:
                    time_s = float(time_mapping[frame_key])
                elif simulation_id in time_mapping and len(discovered_subcases) <= 1:
                    time_s = float(time_mapping[simulation_id])
                else:
                    raise KeyError(f"No physical time supplied for subcase/simulation {frame_key!r}")
                x = float(row[normalized["x_raw"]]); y = float(row[normalized["y_raw"]]); z = float(row[normalized["z_raw"]])
                temp = float(row[normalized["contour_value_raw"]])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Row {line_number}: {exc}") from exc
            if not all(math.isfinite(value) for value in (time_s, x, y, z, temp)):
                raise ValueError(f"Row {line_number}: non-finite labels, coordinates, or temperature are not allowed.")
            if frame_key not in simulation_times:
                simulation_order.append(frame_key)
                simulation_times[frame_key] = time_s
            elif simulation_times[frame_key] != time_s:
                raise ValueError(f"Row {line_number}: subcase/simulation {frame_key!r} maps to more than one time.")
            label = str(row[normalized["simulation_label_raw"]]).strip()
            if frame_key in frame_labels and frame_labels[frame_key] != label:
                raise ValueError(f"Row {line_number}: simulation label changes within frame {frame_key!r}.")
            frame_labels[frame_key] = label
            node_id = str(row[normalized["node_id"]]).strip()
            if not node_id:
                raise ValueError(f"Row {line_number}: node_id is blank.")
            node_pool_header = normalized.get("node_pool_raw")
            node_pool = component_text(row.get(node_pool_header, "")) if node_pool_header else ""
            if has_component_metadata:
                component_id = component_text(row[normalized["component_id_raw"]])
                component_pool = component_text(row[normalized["component_pool_raw"]])
                component_name = component_text(row[normalized["component_name_raw"]])
                identity = (component_id, component_pool, component_name)
                part_identity = identity if any(identity) else None
            else:
                component_id = component_pool = component_name = ""
                part_identity = None
            if part_identity is not None:
                part_identities.add(part_identity)
                saw_identified_node = True
            elif has_component_metadata:
                saw_unidentified_node = True
            node_key = "|".join((node_pool, component_pool, component_id, component_name, node_id)) if (part_identity or node_pool) else node_id
            coordinates = (x, y, z)
            nodes_for_frame = frame_node_coordinates.setdefault(frame_key, {})
            if node_key in nodes_for_frame:
                raise ValueError(f"Row {line_number}: duplicate node/part identity {node_key!r} in frame {frame_key!r}.")
            nodes_for_frame[node_key] = coordinates
            previous_coordinates = node_reference_coordinates.setdefault(node_key, coordinates)
            if any(abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b)) for a, b in zip(coordinates, previous_coordinates)):
                raise ValueError(f"Row {line_number}: coordinates for node/part identity {node_key!r} change between frames.")
            records.append((time_s, x, y, z, temp, node_id, simulation_id, row_subcase, part_identity, node_pool))
    if saw_identified_node and saw_unidentified_node:
        raise ValueError("Component metadata is missing for some nodes; refusing to map a partially identified part field.")
    if source_part_identity is not None:
        selected_part_identity = tuple(component_text(value) for value in source_part_identity)
        if len(selected_part_identity) != 3 or selected_part_identity not in part_identities:
            raise ValueError("Selected HyperView component ID/pool/name is not present in the requested subcase.")
    elif len(part_identities) > 1:
        formatted = [f"ID={item[0] or '?'}; pool={item[1] or '?'}; name={item[2] or '?'}" for item in sorted(part_identities)]
        raise ValueError(
            "The selected HyperView export contains multiple component/part identities. Select one component ID/pool/name "
            "for the mould field: "
            + "; ".join(formatted[:20]))
    elif part_identities:
        selected_part_identity = next(iter(part_identities))
    else:
        selected_part_identity = None
    if selected_part_identity is not None:
        records = [record for record in records if record[8] == selected_part_identity]
    selected_frame_node_sets = {}
    for record in records:
        frame_key = f"{record[7]}::{record[6]}"
        selected_frame_node_sets.setdefault(frame_key, set()).add("|".join((record[9], record[5])))
    if len(selected_frame_node_sets) != len(simulation_order):
        raise ValueError("The selected HyperView component is missing from one or more simulation frames.")
    if not records:
        raise ValueError("The HyperView CSV contains no nodal records for the selected subcase.")
    reference_node_set = next(iter(selected_frame_node_sets.values()))
    for frame_key, node_set in selected_frame_node_sets.items():
        if node_set != reference_node_set:
            missing_nodes = len(reference_node_set - node_set)
            extra_nodes = len(node_set - reference_node_set)
            raise ValueError(
                f"Node coverage differs in frame {frame_key!r}: "
                f"{missing_nodes} missing and {extra_nodes} unexpected node IDs."
            )
    ordered_times = np.asarray([simulation_times[frame_key] for frame_key in simulation_order], dtype=float)
    if ordered_times.size < 2 or np.any(np.diff(ordered_times) <= 0):
        raise ValueError("Simulation times must increase strictly in the HyperView file's simulation order; check the explicit time map.")
    return _HyperViewFieldData(records, simulation_order, simulation_times, frame_labels,
                               str(subcase_id) if subcase_id is not None else None, discovered_subcases,
                               selected_part_identity)


def map_hyperview_nodes_to_hot_face(
    csv_path: str | Path,
    *,
    target_cells_y: int,
    target_cells_z: int,
    target_length_y_m: float,
    target_length_z_m: float,
    coordinate_axis_normal: str,
    plane_position: float,
    plane_tolerance: float,
    coordinate_unit: str,
    time_unit: str,
    temperature_unit: str,
    time_mapping: dict[str, float] | None = None,
    subcase_id: str | None = None,
    source_part_identity: tuple[str, str, str] | None = None,
    swap_in_plane_axes: bool = False,
    flip_u: bool = False,
    flip_v: bool = False,
    neighbours: int = 8,
    source_uv_bounds: tuple[float, float, float, float] | None = None,
    target_uv_coordinates_raw: np.ndarray | None = None,
    target_shape: tuple[int, int] | None = None,
    _raw_field: _HyperViewFieldData | None = None,
) -> MappedFaceHistory:
    """Select a plane of HyperView nodes and IDW-map its temperature history.

    ``plane_position`` and ``plane_tolerance`` use the selected raw coordinate
    unit. The remaining two coordinate axes are scaled over their observed
    bounding rectangle and mapped to the 3D model's y/z face. This is a
    user-directed mapping; it does not identify which Cast nodes form the
    metal/sand interface automatically.
    """
    path = Path(csv_path)
    if coordinate_axis_normal not in {"x", "y", "z"}:
        raise ValueError("Choose x, y, or z as the source plane normal.")
    if coordinate_unit not in _LENGTH_FACTORS:
        raise ValueError("Coordinate unit must be m, cm, or mm.")
    if time_mapping is None and time_unit not in _TIME_FACTORS:
        raise ValueError("Time unit must be s, ms, min, or h.")
    if temperature_unit.upper() not in {"C", "K", "F"}:
        raise ValueError("Temperature unit must be C, K, or F.")
    if target_cells_y < 2 or target_cells_z < 2:
        raise ValueError("Target face needs at least two cells in each direction.")
    if not all(math.isfinite(v) and v > 0 for v in (target_length_y_m, target_length_z_m)):
        raise ValueError("Target face lengths must be positive and finite.")
    if not math.isfinite(plane_position) or not math.isfinite(plane_tolerance) or plane_tolerance < 0:
        raise ValueError("Plane position must be finite and plane tolerance finite and non-negative.")
    if not isinstance(neighbours, int) or not 1 <= neighbours <= 32:
        raise ValueError("IDW neighbour count must be from 1 to 32.")

    raw_field = _raw_field or _read_hyperview_field(
        path, time_unit=time_unit, time_mapping=time_mapping, subcase_id=subcase_id,
        source_part_identity=source_part_identity)
    records = raw_field.records
    simulation_order = raw_field.simulation_order
    simulation_times = raw_field.simulation_times
    discovered_subcases = raw_field.discovered_subcases
    subcase_id = raw_field.subcase_id

    coord_index = {"x": 1, "y": 2, "z": 3}
    axis_index = coord_index[coordinate_axis_normal]
    in_plane_axes = [axis for axis in ("x", "y", "z") if axis != coordinate_axis_normal]
    if swap_in_plane_axes:
        in_plane_axes.reverse()
    u_index, v_index = coord_index[in_plane_axes[0]], coord_index[in_plane_axes[1]]
    selected = [row for row in records if abs(row[axis_index] - plane_position) <= plane_tolerance]
    if source_uv_bounds is not None:
        # A full mould plane can contain unrelated nodes outside the cavity
        # patch; restrict it to this wall before checking coverage/mapping.
        su0, su1, sv0, sv1 = map(float, source_uv_bounds)
        selected = [row for row in selected
                    if su0 - plane_tolerance <= row[u_index] <= su1 + plane_tolerance
                    and sv0 - plane_tolerance <= row[v_index] <= sv1 + plane_tolerance]
    missing_plane_steps = set(simulation_order) - {f"{row[7]}::{row[6]}" for row in selected}
    if missing_plane_steps:
        raise ValueError(f"The selected plane has no nodes at simulation IDs: {', '.join(sorted(missing_plane_steps))}.")
    if len(selected) < 3:
        raise ValueError(f"Only {len(selected)} nodes lie within the chosen plane tolerance; need at least three nodes spanning both in-plane directions.")

    source_uv_raw = np.asarray([[row[u_index], row[v_index]] for row in selected], dtype=float)
    observed_u_min, observed_v_min = np.min(source_uv_raw, axis=0)
    observed_u_max, observed_v_max = np.max(source_uv_raw, axis=0)
    if source_uv_bounds is None:
        u_min, v_min = observed_u_min, observed_v_min
        u_max, v_max = observed_u_max, observed_v_max
    else:
        if len(source_uv_bounds) != 4 or any(not math.isfinite(float(v)) for v in source_uv_bounds):
            raise ValueError("Source in-plane bounds must be four finite values: u_min,u_max,v_min,v_max.")
        u_min, u_max, v_min, v_max = map(float, source_uv_bounds)
        if u_max <= u_min or v_max <= v_min:
            raise ValueError("Source in-plane maxima must exceed minima.")
        span_u, span_v = u_max - u_min, v_max - v_min
        if ((observed_u_max - observed_u_min) < 0.90 * span_u
                or (observed_v_max - observed_v_min) < 0.90 * span_v):
            raise ValueError("Selected cavity-wall nodes cover less than 90% of an in-plane extent; refusing to stretch sparse data over the full wall.")
    if u_max <= u_min or v_max <= v_min:
        raise ValueError("Selected plane nodes must span a non-zero range along both in-plane axes.")
    # Normalize the source point cloud to the target face extents. The model's
    # y dimension is u and z dimension is v, regardless of source-axis names.
    mapped_u = (source_uv_raw[:, 0] - u_min) * target_length_y_m / (u_max - u_min)
    mapped_v = (source_uv_raw[:, 1] - v_min) * target_length_z_m / (v_max - v_min)
    if flip_u:
        mapped_u = target_length_y_m - mapped_u
    if flip_v:
        mapped_v = target_length_z_m - mapped_v
    source_uv = np.column_stack((mapped_u, mapped_v))
    if target_uv_coordinates_raw is not None:
        target_uv = np.asarray(target_uv_coordinates_raw, dtype=float)
        if target_uv.ndim != 2 or target_uv.shape[1] != 2 or not np.all(np.isfinite(target_uv)):
            raise ValueError("Explicit target coordinates must be a finite N by 2 array in the selected raw coordinate unit.")
        if target_shape is None or len(target_shape) != 2 or math.prod(target_shape) != target_uv.shape[0]:
            raise ValueError("Explicit target shape must contain one output location per target coordinate.")
    else:
        target_y, target_z = np.meshgrid(
            (np.arange(target_cells_y) + 0.5) * target_length_y_m / target_cells_y,
            (np.arange(target_cells_z) + 0.5) * target_length_z_m / target_cells_z,
        )
        target_uv = np.column_stack((target_y.ravel(), target_z.ravel()))

    times_s = np.asarray(sorted({row[0] for row in selected}), dtype=float)
    if times_s.size < 2:
        raise ValueError("At least two distinct mapped simulation times are required for a history.")
    if np.any(np.diff(times_s) <= 0):
        raise ValueError("Mapped simulation times are not strictly increasing after unit conversion.")
    unit = temperature_unit.upper()
    mapped_frames: list[np.ndarray] = []
    max_nearest = 0.0
    for time_s in times_s:
        frame = [row for row in selected if row[0] == time_s]
        if len(frame) < 3:
            raise ValueError(f"Simulation time {time_s:g} s has fewer than three nodes on the selected plane.")
        frame_uv_raw = np.asarray([[row[u_index], row[v_index]] for row in frame], dtype=float)
        if target_uv_coordinates_raw is not None:
            frame_uv = frame_uv_raw
        else:
            mapped_u = (frame_uv_raw[:, 0] - u_min) * target_length_y_m / (u_max - u_min)
            mapped_v = (frame_uv_raw[:, 1] - v_min) * target_length_z_m / (v_max - v_min)
            if flip_u:
                mapped_u = target_length_y_m - mapped_u
            if flip_v:
                mapped_v = target_length_z_m - mapped_v
            frame_uv = np.column_stack((mapped_u, mapped_v))
        values = np.asarray([row[4] for row in frame], dtype=float)
        if unit == "K":
            values = values - 273.15
        elif unit == "F":
            values = (values - 32.0) * (5.0 / 9.0)
        if np.any(values < 0):
            raise ValueError("This no-ice prototype cannot use mapped face temperatures below 0 °C.")

        count = min(neighbours, len(frame))
        distances, nearest_indices = cKDTree(frame_uv).query(target_uv, k=count)
        if count == 1:
            distances = distances[:, None]
            nearest_indices = nearest_indices[:, None]
        nearest_distance = float(np.max(distances[:, 0]))
        if target_uv_coordinates_raw is not None:
            nearest_distance *= _LENGTH_FACTORS[coordinate_unit]
        max_nearest = max(max_nearest, nearest_distance)
        nearest_d2 = distances * distances
        exact = nearest_d2 <= 1e-24
        weights = 1.0 / np.maximum(nearest_d2, 1e-24)
        nearest_values = values[nearest_indices]
        weighted = np.sum(weights * nearest_values, axis=1) / np.sum(weights, axis=1)
        if np.any(exact):
            # Multiple coincident nodes are averaged deterministically.
            exact_values = np.where(exact, nearest_values, 0.0)
            exact_means = np.sum(exact_values, axis=1) / np.maximum(np.sum(exact, axis=1), 1)
            weighted = np.where(np.any(exact, axis=1), exact_means, weighted)
        output = weighted
        if target_uv_coordinates_raw is not None:
            mapped_frames.append(output.reshape(target_shape))
        else:
            mapped_frames.append(output.reshape(target_cells_z, target_cells_y))

    part_note = ("component identity unavailable; verify this is the mould part" if raw_field.part_identity is None else
                 "component ID/pool/name=" + "/".join(value or "?" for value in raw_field.part_identity))
    note = (f"Plane {coordinate_axis_normal}={plane_position:g} ± {plane_tolerance:g} {coordinate_unit}; "
            f"source axes {in_plane_axes[0]}/{in_plane_axes[1]} scaled over their observed bounding ranges; "
            f"subcase={subcase_id if subcase_id is not None else 'legacy/unspecified'}; part={part_note}; "
            f"swap={swap_in_plane_axes}, flip_u={flip_u}, flip_v={flip_v}; "
            f"IDW k={neighbours}; time unit={time_unit}; temperature unit={unit}.")
    return MappedFaceHistory(
        times_s=tuple(float(t) for t in times_s), temperatures_c=np.stack(mapped_frames),
        source_node_count=len({row[5] for row in selected if row[0] == times_s[0]}), max_nearest_node_distance_m=max_nearest,
        source_file=str(path), mapping_note=note, source_part_identity=raw_field.part_identity)


def map_hyperview_nodes_to_cavity_walls(
    csv_path: str | Path,
    *,
    cavity_bounds_m: tuple[float, float, float, float, float, float],
    block_lengths_m: tuple[float, float, float],
    target_cells_x: int,
    target_cells_y: int,
    target_cells_z: int,
    coordinate_unit: str,
    plane_tolerance: float,
    temperature_unit: str,
    time_unit: str = "s",
    time_mapping: dict[str, float] | None = None,
    subcase_id: str | None = None,
    source_part_identity: tuple[str, str, str] | None = None,
    neighbours: int = 8,
) -> MappedCavityWallHistory:
    """Map six axis-aligned HyperView planes onto the voxelized cavity walls.

    It samples the global block cell-centre coordinates on the cavity patch,
    preserving the physical offset of the cavity within the mould. Source
    coordinates must share the mould block's axis orientation and origin; no
    CAD registration is performed.
    """
    if coordinate_unit not in _LENGTH_FACTORS:
        raise ValueError("Coordinate unit must be m, cm, or mm.")
    if len(cavity_bounds_m) != 6 or any(not math.isfinite(float(v)) for v in cavity_bounds_m):
        raise ValueError("Cavity bounds must contain six finite values in xmin,xmax,ymin,ymax,zmin,zmax order.")
    if len(block_lengths_m) != 3 or any(not math.isfinite(float(v)) or float(v) <= 0 for v in block_lengths_m):
        raise ValueError("Block lengths must contain three positive finite dimensions in metres.")
    x0, x1, y0, y1, z0, z1 = map(float, cavity_bounds_m)
    if not (x1 > x0 and y1 > y0 and z1 > z0):
        raise ValueError("Cavity maxima must exceed minima on all axes.")
    if any(not isinstance(n, int) or n < 2 for n in (target_cells_x, target_cells_y, target_cells_z)):
        raise ValueError("Target cavity grid dimensions must each be integers of at least two cells.")
    if not math.isfinite(plane_tolerance) or plane_tolerance < 0:
        raise ValueError("Plane tolerance must be finite and non-negative.")
    length_scale = _LENGTH_FACTORS[coordinate_unit]
    raw_field = _read_hyperview_field(
        csv_path, time_unit=time_unit, time_mapping=time_mapping, subcase_id=subcase_id,
        source_part_identity=source_part_identity)
    subcase_id = raw_field.subcase_id
    bounds = (x0 / length_scale, x1 / length_scale,
              y0 / length_scale, y1 / length_scale,
              z0 / length_scale, z1 / length_scale)
    lx, ly, lz = map(float, block_lengths_m)
    xc = (np.arange(target_cells_x) + 0.5) * lx / target_cells_x
    yc = (np.arange(target_cells_y) + 0.5) * ly / target_cells_y
    zc = (np.arange(target_cells_z) + 0.5) * lz / target_cells_z
    specifications = {
        "x_min": ("x", bounds[0], (bounds[2], bounds[3], bounds[4], bounds[5]), yc, zc),
        "x_max": ("x", bounds[1], (bounds[2], bounds[3], bounds[4], bounds[5]), yc, zc),
        "y_min": ("y", bounds[2], (bounds[0], bounds[1], bounds[4], bounds[5]), xc, zc),
        "y_max": ("y", bounds[3], (bounds[0], bounds[1], bounds[4], bounds[5]), xc, zc),
        "z_min": ("z", bounds[4], (bounds[0], bounds[1], bounds[2], bounds[3]), xc, yc),
        "z_max": ("z", bounds[5], (bounds[0], bounds[1], bounds[2], bounds[3]), xc, yc),
    }
    walls: dict[str, np.ndarray] = {}
    counts: dict[str, int] = {}
    distances: dict[str, float] = {}
    expected_times: tuple[float, ...] | None = None
    notes = []
    for wall, (axis, plane, uv_bounds, u_centres_m, v_centres_m) in specifications.items():
        u_low, u_high, v_low, v_high = uv_bounds
        u_indices = np.flatnonzero((u_centres_m >= u_low * length_scale) & (u_centres_m < u_high * length_scale))
        v_indices = np.flatnonzero((v_centres_m >= v_low * length_scale) & (v_centres_m < v_high * length_scale))
        if len(u_indices) < 2 or len(v_indices) < 2:
            raise ValueError(f"Cavity wall {wall} intersects fewer than two grid centres along an in-plane direction; refine the moisture grid or enlarge the cavity.")
        u_target_raw = u_centres_m[u_indices] / length_scale
        v_target_raw = v_centres_m[v_indices] / length_scale
        uu, vv = np.meshgrid(u_target_raw, v_target_raw)
        target_points = np.column_stack((uu.ravel(), vv.ravel()))
        target_shape = (len(v_indices), len(u_indices))
        mapped = map_hyperview_nodes_to_hot_face(
            csv_path,
            target_cells_y=len(u_indices),
            target_cells_z=len(v_indices),
            target_length_y_m=max(float(u_centres_m[-1]), 1e-9),
            target_length_z_m=max(float(v_centres_m[-1]), 1e-9),
            coordinate_axis_normal=axis,
            plane_position=plane,
            plane_tolerance=plane_tolerance,
            coordinate_unit=coordinate_unit,
            time_unit=time_unit,
            temperature_unit=temperature_unit,
            time_mapping=time_mapping,
            subcase_id=subcase_id,
            neighbours=neighbours,
            source_uv_bounds=uv_bounds,
            target_uv_coordinates_raw=target_points,
            target_shape=target_shape,
            _raw_field=raw_field,
        )
        if expected_times is None:
            expected_times = mapped.times_s
        elif mapped.times_s != expected_times:
            raise ValueError(f"Mapped wall {wall} does not have the same physical-time samples as the other cavity walls.")
        if axis == "x":
            full_shape = (target_cells_z, target_cells_y)
        elif axis == "y":
            full_shape = (target_cells_z, target_cells_x)
        else:
            full_shape = (target_cells_y, target_cells_x)
        full_field = np.zeros((len(mapped.times_s),) + full_shape, dtype=float)
        full_field[:, v_indices[:, None], u_indices[None, :]] = mapped.temperatures_c
        walls[wall] = full_field
        counts[wall] = mapped.source_node_count
        distances[wall] = mapped.max_nearest_node_distance_m
        notes.append(f"{wall}: {mapped.source_node_count} nodes")
    assert expected_times is not None
    return MappedCavityWallHistory(
        times_s=expected_times,
        wall_temperatures_c=walls,
        source_node_counts=counts,
        maximum_nearest_node_distance_m=distances,
        source_file=str(Path(csv_path)),
        mapping_note=(f"Subcase={subcase_id if subcase_id is not None else 'unspecified'}; "
                      f"part={('/'.join(value or '?' for value in raw_field.part_identity) if raw_field.part_identity else 'identity unavailable; verify mould-only source')}; "
                      f"coordinates aligned to cavity bounds in {coordinate_unit}; " + "; ".join(notes)),
        source_part_identity=raw_field.part_identity,
    )
