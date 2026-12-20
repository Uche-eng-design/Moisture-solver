"""Grid-based liquid-water enrichment analysis beside a voxelized cavity.

This post-processor reports a threshold-defined enrichment band. It is not a
phase-front tracker or a claim that every enriched cell condensed in place.
"""

from __future__ import annotations

import math

import numpy as np


_FACE_DIRECTIONS = (
    ("x_min", 0, 0, -1, 0),
    ("x_max", 0, 0, 1, 0),
    ("y_min", 0, -1, 0, 1),
    ("y_max", 0, 1, 0, 1),
    ("z_min", -1, 0, 0, 2),
    ("z_max", 1, 0, 0, 2),
)


def analyze_cavity_interface_moisture_enrichment(result, *, excess_water_kg_per_kg_dry: float):
    """Measure contiguous enriched sand depth along cavity-interface normals.

    Each sand/cavity voxel face is an equally sized sample patch for its
    Cartesian orientation. From the first sand cell at that face, the method
    follows a straight grid ray away from the cavity and counts consecutive
    cells above the threshold. Curved cavities therefore produce orientation
    bins (``x_min`` etc.), not six physical cavity walls.
    """
    threshold = float(excess_water_kg_per_kg_dry)
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("The excess liquid-water threshold must be positive and finite (kg/kg dry sand).")
    config = result.config
    if config.cavity_bounds_m is None:
        raise ValueError("Cavity-interface moisture-layer analysis requires a cavity-mode 3D result.")
    times = np.asarray(result.times_s, dtype=float)
    liquid = np.asarray(result.liquid_water_kg_m3, dtype=float)
    if times.ndim != 1 or times.size < 1 or not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("The result needs finite, strictly increasing output times.")
    if liquid.shape[0] != times.size or liquid.shape[1:] != tuple(result.grid_shape):
        raise ValueError("Liquid-water field dimensions do not match the result time/grid metadata.")
    if not math.isfinite(config.dry_bulk_density_kg_m3) or config.dry_bulk_density_kg_m3 <= 0:
        raise ValueError("Dry bulk density must be positive and finite.")

    nz, ny, nx = result.grid_shape
    dx, dy, dz = (result.lengths_m[0] / nx, result.lengths_m[1] / ny, result.lengths_m[2] / nz)
    spacing_by_axis = (dx, dy, dz)
    area_by_axis = (dy * dz, dx * dz, dx * dy)
    sand_mask = np.asarray(result.sand_mask, dtype=bool)
    if sand_mask.shape != (nz, ny, nx):
        raise ValueError("Sand mask dimensions do not match the result grid metadata.")
    cavity_mask = ~sand_mask
    if not np.any(cavity_mask) or not np.any(sand_mask):
        raise ValueError("The result must contain both cavity cells and sand cells.")

    # Store each cavity-facing sand cell, the outward grid direction, and its
    # face orientation. Counting face patches preserves edge/corner area as
    # separate orthogonal portions of the voxelized interface.
    patches: dict[str, list[tuple[tuple[int, int, int], tuple[int, int, int], float, float]]] = {
        name: [] for name, *_ in _FACE_DIRECTIONS
    }
    for cavity_k, cavity_j, cavity_i in np.argwhere(cavity_mask):
        for name, dk, dj, di, axis_index in _FACE_DIRECTIONS:
            sand_k, sand_j, sand_i = cavity_k + dk, cavity_j + dj, cavity_i + di
            if (0 <= sand_k < nz and 0 <= sand_j < ny and 0 <= sand_i < nx
                    and sand_mask[sand_k, sand_j, sand_i]):
                patches[name].append(((int(sand_k), int(sand_j), int(sand_i)),
                                      (dk, dj, di), spacing_by_axis[axis_index], area_by_axis[axis_index]))
    if not any(patches.values()):
        raise ValueError("The voxelized cavity has no sand/cavity interface faces.")

    threshold_fraction = config.initial_moisture_kg_per_kg_dry_sand + threshold
    rows = []
    for frame, time_s in enumerate(times):
        for name, *_ in _FACE_DIRECTIONS:
            face_patches = patches[name]
            thicknesses = []
            areas = []
            for start, direction, spacing, area in face_patches:
                k, j, i = start
                count = 0
                while 0 <= k < nz and 0 <= j < ny and 0 <= i < nx and sand_mask[k, j, i]:
                    value = float(liquid[frame, k, j, i] / config.dry_bulk_density_kg_m3)
                    if not math.isfinite(value):
                        raise ValueError(f"Non-finite liquid inventory adjacent to {name} at time {time_s:g} s.")
                    if value + 1e-12 < threshold_fraction:
                        break
                    count += 1
                    k += direction[0]
                    j += direction[1]
                    i += direction[2]
                thicknesses.append(count * spacing)
                areas.append(area)

            values = np.asarray(thicknesses, dtype=float)
            weights = np.asarray(areas, dtype=float)
            positive = values[values > 0]
            patch_area = float(np.sum(weights))
            if values.size:
                weighted_mean = float(np.average(values, weights=weights))
                area_coverage = float(np.sum(weights[values > 0]) / patch_area)
                median = float(np.median(values))
                p90 = float(np.percentile(values, 90))
                maximum = float(np.max(values))
            else:
                weighted_mean = median = p90 = maximum = area_coverage = 0.0
            rows.append({
                "time_s": float(time_s),
                "wall": name,  # Legacy field name; curved shapes use this as an orientation bin.
                "orientation_bin": name,
                "columns_sampled": int(values.size),
                "interface_area_m2": patch_area,
                "excess_liquid_water_threshold_kg_per_kg_dry": threshold,
                "absolute_liquid_water_threshold_kg_per_kg_dry": threshold_fraction,
                "wall_area_coverage_fraction": area_coverage,
                "interface_area_coverage_fraction": area_coverage,
                "mean_band_thickness_m_including_zero_columns": weighted_mean,
                "median_band_thickness_m_including_zero_columns": median,
                "median_positive_band_thickness_m": float(np.median(positive)) if positive.size else 0.0,
                "p90_band_thickness_m": p90,
                "maximum_band_thickness_m": maximum,
            })

    metadata = {
        "format": "foundry-cavity-interface-moisture-enrichment-analysis",
        "format_version": 2,
        "method": "contiguous thresholded liquid-water enrichment along Cartesian rays from voxelized sand/cavity interface faces",
        "cavity_shape": config.cavity_shape,
        "cavity_axis": config.cavity_axis,
        "orientation_bins": [name for name, *_ in _FACE_DIRECTIONS],
        "orientation_bins_are_physical_walls": config.cavity_shape == "box",
        "initial_mobile_moisture_kg_per_kg_dry": config.initial_moisture_kg_per_kg_dry_sand,
        "excess_liquid_water_threshold_kg_per_kg_dry": threshold,
        "absolute_liquid_water_threshold_kg_per_kg_dry": threshold_fraction,
        "grid_shape_zyx": list(result.grid_shape),
        "cell_spacing_xyz_m": [dx, dy, dz],
        "cavity_bounds_m": list(config.cavity_bounds_m),
        "limitations": [
            "This reports threshold-defined liquid-water enrichment, not a thermodynamic phase boundary or direct measurement of a condensed-moisture layer.",
            "It subtracts the uniform initial mobile-water fraction as a baseline; initial spatial moisture variation is not represented.",
            "Each voxelized sand/cavity face is sampled independently; curved-shape orientation bins combine disconnected surface patches with the same Cartesian face normal.",
            "Rays follow Cartesian grid directions and can overstate thickness where a curved surface normal is oblique; the voxelized geometry has stair-step boundaries and no cut-cell or CAD-area correction.",
            "Thickness is limited by grid resolution; no sub-cell interpolation or mesh-volume weighting is used.",
            "The underlying moisture solver is experimental and unvalidated. The output is a model diagnostic, not an engineering prediction.",
        ],
    }
    return rows, metadata


# Preserve imports used by earlier 3.9.x projects and scripts.
analyze_cavity_wall_moisture_layers = analyze_cavity_interface_moisture_enrichment
