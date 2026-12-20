"""Level 1 per-triangle conduction and apparent-latent-heat estimate.

Uses measured nodal surface temperatures and a triangular cavity mesh. Triangle
area is computed from its vertices. Each triangle drives an independent 1D
implicit conduction column into the sand. There is no moisture transport or
condensation in this level.
"""

from __future__ import annotations

from dataclasses import dataclass
import csv
import math
from pathlib import Path
from typing import Sequence

import numpy as np


@dataclass(frozen=True)
class SurfaceTriangle:
    element_id: str
    region_id: str
    node_ids: tuple[str, str, str]


@dataclass(frozen=True)
class LevelOneConfig:
    dry_density_kg_m3: float
    sand_cp_j_kgk: float
    conductivity_wet_w_mk: float
    conductivity_dry_w_mk: float
    mobile_water_kg_per_kg_dry: float
    initial_sand_temperature_c: float
    ambient_temperature_c: float
    depth_m: float
    cells: int
    latent_heat_j_kg: float = 2_256_000.0
    evaporation_band_low_c: float = 95.0
    evaporation_band_high_c: float = 105.0
    outside_heat_transfer_w_m2k: float = 10.0
    max_internal_step_s: float = 0.25
    far_boundary: str = "adiabatic"
    max_total_cell_steps: int = 50_000_000
    specific_heat_table: tuple[tuple[float, float], ...] = ()
    conductivity_table: tuple[tuple[float, float], ...] = ()

    def validate(self):
        positive = {
            "dry density": self.dry_density_kg_m3,
            "specific heat": self.sand_cp_j_kgk,
            "wet conductivity": self.conductivity_wet_w_mk,
            "dry conductivity": self.conductivity_dry_w_mk,
            "column depth": self.depth_m,
            "latent heat": self.latent_heat_j_kg,
            "maximum internal step": self.max_internal_step_s,
        }
        if any(not math.isfinite(v) or v <= 0 for v in positive.values()):
            raise ValueError("Density, heat capacity, conductivities, depth, latent heat and timestep must be finite and positive.")
        if not math.isfinite(self.mobile_water_kg_per_kg_dry) or not 0 <= self.mobile_water_kg_per_kg_dry <= 0.5:
            raise ValueError("Mobile water must be between 0 and 0.5 kg per kg dry sand.")
        if any(not math.isfinite(v) or v < 0 for v in (self.initial_sand_temperature_c, self.ambient_temperature_c)):
            raise ValueError("This Level 1 model does not represent ice; initial and ambient temperatures must be non-negative °C.")
        if not (0 <= self.evaporation_band_low_c < self.evaporation_band_high_c <= 647.096 - 273.15):
            raise ValueError("The evaporation band must increase and stay at or below water's critical temperature.")
        if not math.isfinite(self.outside_heat_transfer_w_m2k) or self.outside_heat_transfer_w_m2k < 0:
            raise ValueError("Outside heat-transfer coefficient must be finite and non-negative.")
        if not isinstance(self.cells, int) or not 3 <= self.cells <= 500:
            raise ValueError("Column cell count must be an integer from 3 to 500.")
        if self.far_boundary not in {"adiabatic", "ambient_convection"}:
            raise ValueError("Far boundary must be adiabatic or ambient_convection.")
        if self.far_boundary == "ambient_convection" and self.outside_heat_transfer_w_m2k <= 0:
            raise ValueError("Ambient-convection boundary requires a positive heat-transfer coefficient.")
        if not isinstance(self.max_total_cell_steps, int) or self.max_total_cell_steps < 1:
            raise ValueError("Maximum total cell-step budget must be a positive integer.")
        for name, table in (("specific heat", self.specific_heat_table), ("conductivity", self.conductivity_table)):
            if table and (len(table) < 2 or any(
                    not math.isfinite(t) or not math.isfinite(v) or v <= 0
                    for t, v in table
                ) or any(table[i + 1][0] <= table[i][0] for i in range(len(table) - 1))):
                raise ValueError(f"{name.title()} table must contain at least two ordered, finite, positive-value rows.")


@dataclass(frozen=True)
class LevelOneResult:
    times_s: np.ndarray
    element_ids: tuple[str, ...]
    region_ids: tuple[str, ...]
    areas_m2: np.ndarray
    centroids_m: np.ndarray
    steam_rate_kg_s: np.ndarray  # (time, element), frame 0 is zero
    cumulative_steam_kg: np.ndarray  # (time, element)
    net_boundary_heat_rate_w: np.ndarray  # (time, element), positive into sand
    cumulative_net_boundary_heat_j: np.ndarray  # (time, element)
    surface_temperature_c: np.ndarray  # (time, element)
    final_temperature_c: np.ndarray  # (element, depth-cell)
    energy_residual_j: float
    integrated_net_boundary_heat_j: float
    estimated_internal_steps: int
    config: LevelOneConfig
    property_table_status: str

    def region_rates(self) -> dict[str, np.ndarray]:
        regions = sorted(set(self.region_ids))
        return {region: np.sum(self.steam_rate_kg_s[:, np.asarray(self.region_ids) == region], axis=1)
                for region in regions}

    def region_heat_rates(self) -> dict[str, np.ndarray]:
        regions = sorted(set(self.region_ids))
        return {region: np.sum(self.net_boundary_heat_rate_w[:, np.asarray(self.region_ids) == region], axis=1)
                for region in regions}


def read_nodes_csv(path: str | Path) -> dict[str, tuple[float, float, float]]:
    """Read node_id,x_m,y_m,z_m coordinates."""
    result = {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"node_id", "x_m", "y_m", "z_m"}
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ValueError("Node mesh CSV must have columns node_id,x_m,y_m,z_m.")
        for row_number, row in enumerate(reader, 2):
            node_id = row["node_id"].strip()
            if not node_id or node_id in result:
                raise ValueError(f"Node mesh row {row_number} has an empty or duplicate node_id.")
            point = tuple(float(row[key]) for key in ("x_m", "y_m", "z_m"))
            if any(not math.isfinite(v) for v in point):
                raise ValueError(f"Node mesh row {row_number} contains a non-finite coordinate.")
            result[node_id] = point
    if not result:
        raise ValueError("Node mesh CSV contains no nodes.")
    return result


def read_triangles_csv(path: str | Path) -> tuple[SurfaceTriangle, ...]:
    """Read element_id,region_id,node1_id,node2_id,node3_id triangle connectivity."""
    items = []
    seen = set()
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"element_id", "region_id", "node1_id", "node2_id", "node3_id"}
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ValueError("Triangle CSV must have columns element_id,region_id,node1_id,node2_id,node3_id.")
        for row_number, row in enumerate(reader, 2):
            element_id = row["element_id"].strip()
            region_id = row["region_id"].strip()
            node_ids = tuple(row[key].strip() for key in ("node1_id", "node2_id", "node3_id"))
            if not element_id or not region_id or not all(node_ids) or element_id in seen:
                raise ValueError(f"Triangle row {row_number} has empty identities or a duplicate element_id.")
            if len(set(node_ids)) != 3:
                raise ValueError(f"Triangle row {row_number} must refer to three different nodes.")
            seen.add(element_id)
            items.append(SurfaceTriangle(element_id, region_id, node_ids))
    if not items:
        raise ValueError("Triangle CSV contains no surface elements.")
    return tuple(items)


def read_nodal_temperature_csv(path: str | Path):
    """Read node_id,time_s,temperature_c; require unique node/time pairs."""
    data: dict[str, dict[float, float]] = {}
    times = set()
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"node_id", "time_s", "temperature_c"}
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ValueError("Thermal history CSV must have columns node_id,time_s,temperature_c.")
        for row_number, row in enumerate(reader, 2):
            node_id = row["node_id"].strip()
            time_s = float(row["time_s"])
            temperature_c = float(row["temperature_c"])
            if not node_id or not math.isfinite(time_s) or not math.isfinite(temperature_c) or time_s < 0:
                raise ValueError(f"Thermal history row {row_number} has invalid identity, time, or temperature.")
            series = data.setdefault(node_id, {})
            if time_s in series:
                if not math.isclose(series[time_s], temperature_c, rel_tol=0.0, abs_tol=1e-9):
                    raise ValueError(f"Conflicting temperatures for node {node_id} at {time_s:g} s.")
                raise ValueError(f"Duplicate node/time sample for node {node_id} at {time_s:g} s.")
            series[time_s] = temperature_c
            times.add(time_s)
    axis = np.asarray(sorted(times), dtype=float)
    if axis.size < 2 or np.any(np.diff(axis) <= 0):
        raise ValueError("Thermal history must contain at least two distinct, increasing times.")
    if len(data) > 2_000_000 or sum(map(len, data.values())) > 50_000_000:
        raise ValueError("Thermal history exceeds the Level 1 import safety limit (2M nodes / 50M samples).")
    return axis, data


def triangle_area_and_centroid(nodes: dict[str, tuple[float, float, float]], triangle: SurfaceTriangle):
    try:
        points = np.asarray([nodes[node] for node in triangle.node_ids], dtype=float)
    except KeyError as exc:
        raise ValueError(f"Element {triangle.element_id} refers to node {exc.args[0]} missing from the mesh.") from exc
    area = 0.5 * float(np.linalg.norm(np.cross(points[1] - points[0], points[2] - points[0])))
    if not math.isfinite(area) or area <= 1e-14:
        raise ValueError(f"Element {triangle.element_id} has zero or invalid triangle area.")
    return area, np.mean(points, axis=0)


def _apparent_fraction(temperature, lo, hi):
    return np.clip((temperature - lo) / (hi - lo), 0.0, 1.0)


def _piecewise_integral(temperature, table, fallback):
    """Integral of piecewise-linear Cp from 0 C to temperature; endpoints clamp."""
    if not table:
        return fallback * temperature
    x = np.asarray([row[0] for row in table], dtype=float)
    y = np.asarray([row[1] for row in table], dtype=float)
    knots = np.concatenate(([x[0]], x[1:-1], [x[-1]]))
    areas = (y[:-1] + y[1:]) * 0.5 * np.diff(x)
    cumulative = np.concatenate(([0.0], np.cumsum(areas)))
    t = np.asarray(temperature, dtype=float)
    clipped = np.clip(t, x[0], x[-1])
    result = np.interp(clipped, x, cumulative)
    below = t < x[0]
    above = t > x[-1]
    result = np.where(below, cumulative[0] + (t - x[0]) * y[0], result)
    result = np.where(above, cumulative[-1] + (t - x[-1]) * y[-1], result)
    return result


def _specific_heat(temperature, table, fallback):
    if not table:
        return np.full_like(np.asarray(temperature, dtype=float), fallback)
    return np.interp(temperature, [r[0] for r in table], [r[1] for r in table])


def _conductivity(temperature, table, fallback):
    if not table:
        return np.full_like(np.asarray(temperature, dtype=float), fallback)
    return np.interp(temperature, [r[0] for r in table], [r[1] for r in table])


def _solve_tridiagonal_batched(lower, diagonal, upper, rhs):
    """Thomas algorithm over (element, cell) arrays."""
    count, cells = rhs.shape
    cprime = np.zeros((count, cells), dtype=float)
    dprime = np.zeros((count, cells), dtype=float)
    denom = diagonal[:, 0]
    cprime[:, 0] = upper[:, 0] / denom
    dprime[:, 0] = rhs[:, 0] / denom
    for index in range(1, cells):
        denom = diagonal[:, index] - lower[:, index - 1] * cprime[:, index - 1]
        cprime[:, index] = (upper[:, index] / denom) if index < cells - 1 else 0.0
        dprime[:, index] = (rhs[:, index] - lower[:, index - 1] * dprime[:, index - 1]) / denom
    result = np.empty_like(rhs)
    result[:, -1] = dprime[:, -1]
    for index in range(cells - 2, -1, -1):
        result[:, index] = dprime[:, index] - cprime[:, index] * result[:, index + 1]
    return result


def run_level_one(
    nodes: dict[str, tuple[float, float, float]],
    triangles: Sequence[SurfaceTriangle],
    times_s: Sequence[float],
    nodal_temperatures_c: dict[str, dict[float, float]],
    config: LevelOneConfig,
) -> LevelOneResult:
    """Run one independent implicit sand column for each triangle element."""
    config.validate()
    if not triangles:
        raise ValueError("Provide at least one cavity surface triangle.")
    if len(triangles) > 20_000:
        raise ValueError("Level 1 is limited to 20,000 surface triangles per run.")
    times = np.asarray(times_s, dtype=float)
    if times.ndim != 1 or times.size < 2 or not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Thermal history times must be finite and strictly increasing.")
    time_set = set(map(float, times))
    for triangle in triangles:
        for node in triangle.node_ids:
            if node not in nodal_temperatures_c:
                raise ValueError(f"No thermal history exists for mesh node {node}.")
            if set(nodal_temperatures_c[node]) != time_set:
                raise ValueError(f"Node {node} does not have exactly the requested thermal frames.")

    elements = len(triangles)
    if times.size * elements > 5_000_000:
        raise ValueError(
            f"Saved output would contain {times.size * elements:,} time-element records, above the "
            "5,000,000-record memory limit. Reduce the surface mesh or output-frame count."
        )
    areas = np.empty(elements, dtype=float)
    centroids = np.empty((elements, 3), dtype=float)
    surface_temperature = np.empty((times.size, elements), dtype=float)
    for element_index, triangle in enumerate(triangles):
        areas[element_index], centroids[element_index] = triangle_area_and_centroid(nodes, triangle)
        for frame, time_s in enumerate(times):
            surface_temperature[frame, element_index] = sum(
                nodal_temperatures_c[node][float(time_s)] for node in triangle.node_ids
            ) / 3.0

    dx = config.depth_m / config.cells
    dt_intervals = np.diff(times)
    estimated_steps = int(sum(math.ceil(interval / config.max_internal_step_s) for interval in dt_intervals))
    estimated_work = estimated_steps * elements * config.cells
    if estimated_work > config.max_total_cell_steps:
        raise ValueError(
            f"Estimated Level 1 work is {estimated_work:,} cell-steps, above the "
            f"{config.max_total_cell_steps:,} budget. Reduce triangles, output frames, depth cells, or duration."
        )

    lo, hi = config.evaporation_band_low_c, config.evaporation_band_high_c
    bandwidth = hi - lo
    initial_progress_1d = float(_apparent_fraction(config.initial_sand_temperature_c, lo, hi))
    old_t = np.full((elements, config.cells), config.initial_sand_temperature_c, dtype=float)
    progress = np.full_like(old_t, initial_progress_1d)
    initial_progress = np.full_like(old_t, initial_progress_1d)
    dry_mass_per_area = config.dry_density_kg_m3 * dx
    water_per_area_by_cell = dry_mass_per_area * config.mobile_water_kg_per_kg_dry
    total_heat_j_m2 = np.zeros(elements, dtype=float)
    cumulative_by_area = np.zeros(elements, dtype=float)
    rates = np.zeros((times.size, elements), dtype=float)
    cumulative = np.zeros_like(rates)
    heat_rates = np.zeros_like(rates)
    cumulative_heat = np.zeros_like(rates)
    total_steps = 0
    max_iter = 80
    tolerance_c = 1e-6
    t0 = config.initial_sand_temperature_c

    def enthalpy(temp, current_progress):
        return config.dry_density_kg_m3 * (
            _piecewise_integral(temp, config.specific_heat_table, config.sand_cp_j_kgk)
            - _piecewise_integral(t0, config.specific_heat_table, config.sand_cp_j_kgk)
            + config.mobile_water_kg_per_kg_dry * config.latent_heat_j_kg * (current_progress - initial_progress)
        )

    for frame in range(1, times.size):
        interval = float(times[frame] - times[frame - 1])
        substeps = max(1, math.ceil(interval / config.max_internal_step_s))
        dt = interval / substeps
        interval_evap_kg_m2 = np.zeros(elements, dtype=float)
        interval_heat_j = np.zeros(elements, dtype=float)
        for substep in range(substeps):
            fraction_time = (substep + 1) / substeps
            boundary = surface_temperature[frame - 1] + fraction_time * (
                surface_temperature[frame] - surface_temperature[frame - 1])
            old_h = enthalpy(old_t, progress)
            guess = old_t.copy()
            converged = False
            for _iteration in range(max_iter):
                f_temp = _apparent_fraction(guess, lo, hi)
                new_progress = np.maximum(progress, f_temp)
                k_base = _conductivity(guess, config.conductivity_table, config.conductivity_dry_w_mk)
                wet_ratio = config.conductivity_wet_w_mk / config.conductivity_dry_w_mk
                k_cells = k_base * (1.0 + (wet_ratio - 1.0) * (1.0 - new_progress))
                k_faces = 2.0 * k_cells[:, :-1] * k_cells[:, 1:] / np.maximum(
                    k_cells[:, :-1] + k_cells[:, 1:], 1e-30)
                g_inner = k_faces / dx
                g_surface = 2.0 * k_cells[:, 0] / dx
                g_far = (config.outside_heat_transfer_w_m2k
                         if config.far_boundary == "ambient_convection" else 0.0)
                q_left = np.empty_like(guess)
                q_right = np.empty_like(guess)
                q_left[:, 0] = g_surface * (boundary - guess[:, 0])
                q_left[:, 1:] = g_inner * (guess[:, :-1] - guess[:, 1:])
                q_right[:, :-1] = q_left[:, 1:]
                q_right[:, -1] = g_far * (guess[:, -1] - config.ambient_temperature_c)
                residual = (enthalpy(guess, new_progress) - old_h) * dx - dt * (q_left - q_right)
                phase_active = (guess > lo) & (guess < hi) & (f_temp > progress + 1e-14)
                heat_capacity = config.dry_density_kg_m3 * (
                    _specific_heat(guess, config.specific_heat_table, config.sand_cp_j_kgk)
                    + phase_active * config.mobile_water_kg_per_kg_dry
                    * config.latent_heat_j_kg / bandwidth
                )
                diagonal = heat_capacity * dx + dt * g_far
                diagonal[:, 0] += dt * g_surface
                diagonal[:, :-1] += dt * g_inner
                diagonal[:, 1:] += dt * g_inner
                lower = -dt * g_inner
                upper = -dt * g_inner
                correction = _solve_tridiagonal_batched(lower, diagonal, upper, -residual)
                # The latent band and moisture-dependent k are piecewise nonlinear.
                # Damping prevents the Newton update from jumping across a band edge.
                if config.mobile_water_kg_per_kg_dry > 0:
                    correction *= 0.5
                guess += correction
                if float(np.max(np.abs(correction))) <= tolerance_c:
                    converged = True
                    break
            if not converged:
                raise ArithmeticError(f"Implicit Level 1 conduction did not converge at frame {frame}, substep {substep}; last correction was {float(np.max(np.abs(correction))):.4g} °C. Reduce the time step or review inputs.")
            f_new = _apparent_fraction(guess, lo, hi)
            new_progress = np.maximum(progress, f_new)
            evaporated = water_per_area_by_cell * (new_progress - progress)
            interval_evap_kg_m2 += np.sum(evaporated, axis=1)
            # Re-evaluate boundary fluxes using the converged field.
            k_base = _conductivity(guess, config.conductivity_table, config.conductivity_dry_w_mk)
            wet_ratio = config.conductivity_wet_w_mk / config.conductivity_dry_w_mk
            k_cells = k_base * (1.0 + (wet_ratio - 1.0) * (1.0 - new_progress))
            q_surface = (2.0 * k_cells[:, 0] / dx) * (boundary - guess[:, 0])
            q_far = ((config.outside_heat_transfer_w_m2k * (guess[:, -1] - config.ambient_temperature_c))
                     if config.far_boundary == "ambient_convection" else np.zeros(elements))
            total_heat_j_m2 += (q_surface - q_far) * dt
            interval_heat_j += (q_surface - q_far) * dt * areas
            old_t = guess
            progress = new_progress
            total_steps += 1
        rates[frame] = interval_evap_kg_m2 * areas / interval
        cumulative_by_area += interval_evap_kg_m2 * areas
        cumulative[frame] = cumulative_by_area
        heat_rates[frame] = interval_heat_j / interval
        cumulative_heat[frame] = cumulative_heat[frame - 1] + interval_heat_j

    final_h_by_area = np.sum(enthalpy(old_t, progress) * dx, axis=1)
    residuals = final_h_by_area - total_heat_j_m2
    energy_residual = float(np.sum(residuals * areas))
    total_heat = float(np.sum(total_heat_j_m2 * areas))
    if config.specific_heat_table and config.conductivity_table:
        common_lo = max(config.specific_heat_table[0][0], config.conductivity_table[0][0])
        common_hi = min(config.specific_heat_table[-1][0], config.conductivity_table[-1][0])
        table_status = (f"Cast/reference Cp and conductivity tables applied over their common {common_lo:g} to "
                        f"{common_hi:g} °C range. Internal sand temperatures outside the range use the nearest "
                        "endpoint property; inspect exported sand temperatures before interpreting results.")
    else:
        table_status = "Temperature tables unavailable; the user-entered constant Cp and conductivity values were used."
    return LevelOneResult(
        times_s=times,
        element_ids=tuple(triangle.element_id for triangle in triangles),
        region_ids=tuple(triangle.region_id for triangle in triangles),
        areas_m2=areas,
        centroids_m=centroids,
        steam_rate_kg_s=rates,
        cumulative_steam_kg=cumulative,
        net_boundary_heat_rate_w=heat_rates,
        cumulative_net_boundary_heat_j=cumulative_heat,
        surface_temperature_c=surface_temperature,
        final_temperature_c=old_t,
        energy_residual_j=energy_residual,
        integrated_net_boundary_heat_j=total_heat,
        estimated_internal_steps=total_steps,
        config=config,
        property_table_status=table_status,
    )
