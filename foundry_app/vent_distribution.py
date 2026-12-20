"""Steady Darcy pressure and outlet attribution on a Cartesian sand domain.

This is a low-gauge-pressure, single-gas screening model. It attributes each
localized gas source to individual vent/outlet conductances by linear
superposition. It is not a cavity-fill or compressible multiphase solver.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu


@dataclass(frozen=True)
class GasSource:
    region_id: str
    x_m: float
    y_m: float
    z_m: float
    flow_m3_s: float


@dataclass(frozen=True)
class VentOutlet:
    vent_id: str
    face: str
    x_m: float
    y_m: float
    z_m: float
    diameter_m: float
    length_m: float
    loss_coefficient: float = 0.0


@dataclass(frozen=True)
class VentDistributionConfig:
    lengths_m: tuple[float, float, float]
    cells_xyz: tuple[int, int, int]
    permeability_xyz_m2: tuple[float, float, float]
    gas_viscosity_pa_s: float = 1.8e-5
    allowable_gauge_pressure_pa: float | None = None
    open_sand_faces: tuple[str, ...] = ()

    def validate(self) -> None:
        if len(self.lengths_m) != 3 or any(not math.isfinite(v) or v <= 0 for v in self.lengths_m):
            raise ValueError("Domain lengths must be three finite positive values in metres.")
        if len(self.cells_xyz) != 3 or any(not isinstance(v, int) or v < 2 or v > 80 for v in self.cells_xyz):
            raise ValueError("Grid dimensions must be three integers from 2 to 80.")
        if math.prod(self.cells_xyz) > 50_000:
            raise ValueError("Regional vent grid is limited to 50,000 cells for the sparse pressure solve.")
        if len(self.permeability_xyz_m2) != 3 or any(not math.isfinite(v) or v <= 0 for v in self.permeability_xyz_m2):
            raise ValueError("Kx, Ky and Kz must be finite positive intrinsic permeabilities in m².")
        if not math.isfinite(self.gas_viscosity_pa_s) or self.gas_viscosity_pa_s <= 0:
            raise ValueError("Gas viscosity must be finite and positive in Pa·s.")
        if self.allowable_gauge_pressure_pa is not None and (
                not math.isfinite(self.allowable_gauge_pressure_pa) or self.allowable_gauge_pressure_pa <= 0):
            raise ValueError("Allowable gauge pressure must be finite and positive when supplied.")
        faces = {"x_min", "x_max", "y_min", "y_max", "z_min", "z_max"}
        if len(set(self.open_sand_faces)) != len(self.open_sand_faces) or not set(self.open_sand_faces) <= faces:
            raise ValueError("Open sand faces contains an unknown or repeated face.")


@dataclass(frozen=True)
class VentDistributionResult:
    pressure_pa: np.ndarray
    cell_center_xyz_m: tuple[np.ndarray, np.ndarray, np.ndarray]
    region_to_vent_flow_m3_s: dict[str, dict[str, float]]
    region_source_flow_m3_s: dict[str, float]
    region_pressure_max_pa: dict[str, float]
    region_pressure_mean_pa: dict[str, float]
    region_margin: dict[str, float | None]
    vent_flow_m3_s: dict[str, float]
    outlet_flow_fraction: dict[str, float | None]
    source_balance_error_m3_s: float
    method: str = "steady incompressible single-gas Darcy network; linear source superposition"


_FACE_INFO = {
    "x_min": (0, 0, -1), "x_max": (0, -1, 1),
    "y_min": (1, 1, -1), "y_max": (1, -1, 1),
    "z_min": (2, 2, -1), "z_max": (2, -1, 1),
}


def _flat_index(ix: int, iy: int, iz: int, nx: int, ny: int) -> int:
    return (iz * ny + iy) * nx + ix


def _cell_for_point(point: Sequence[float], config: VentDistributionConfig) -> tuple[int, int, int]:
    nx, ny, nz = config.cells_xyz
    spacing = tuple(length / count for length, count in zip(config.lengths_m, config.cells_xyz))
    indices = tuple(int(math.floor(value / step)) for value, step in zip(point, spacing))
    if any(i < 0 or i >= n for i, n in zip(indices, config.cells_xyz)):
        raise ValueError(f"Point {tuple(point)} lies outside the mould-domain box.")
    return indices


def _validate_sources(sources: Sequence[GasSource], config: VentDistributionConfig):
    if not sources:
        raise ValueError("Provide at least one regional gas source.")
    grouped: dict[str, dict[int, float]] = {}
    totals: dict[str, float] = {}
    for source in sources:
        if not source.region_id.strip():
            raise ValueError("Every gas source needs a region_id.")
        values = (source.x_m, source.y_m, source.z_m, source.flow_m3_s)
        if any(not math.isfinite(value) for value in values) or source.flow_m3_s < 0:
            raise ValueError("Source positions and flow must be finite; flow cannot be negative.")
        ix, iy, iz = _cell_for_point((source.x_m, source.y_m, source.z_m), config)
        cell = _flat_index(ix, iy, iz, config.cells_xyz[0], config.cells_xyz[1])
        bucket = grouped.setdefault(source.region_id, {})
        bucket[cell] = bucket.get(cell, 0.0) + source.flow_m3_s
        totals[source.region_id] = totals.get(source.region_id, 0.0) + source.flow_m3_s
    if any(total <= 0 for total in totals.values()):
        raise ValueError("Each region must have a positive total gas generation rate.")
    return grouped, totals


def _outlet_conductances(config: VentDistributionConfig, vents: Sequence[VentOutlet]):
    nx, ny, nz = config.cells_xyz
    dx, dy, dz = tuple(length / count for length, count in zip(config.lengths_m, config.cells_xyz))
    spacing = (dx, dy, dz)
    result: dict[str, list[tuple[int, float]]] = {}
    occupied: set[tuple[str, int]] = set()
    for vent in vents:
        if not vent.vent_id.strip() or vent.face not in _FACE_INFO:
            raise ValueError("Every vent needs an ID and a valid outer face.")
        if any(not math.isfinite(v) for v in (vent.x_m, vent.y_m, vent.z_m, vent.diameter_m, vent.length_m, vent.loss_coefficient)):
            raise ValueError(f"Vent {vent.vent_id} contains a non-finite value.")
        if vent.diameter_m <= 0 or vent.length_m <= 0 or vent.loss_coefficient < 0:
            raise ValueError(f"Vent {vent.vent_id} needs positive diameter/length and non-negative K.")
        axis, boundary_index, sign = _FACE_INFO[vent.face]
        point = (vent.x_m, vent.y_m, vent.z_m)
        domain_face = 0.0 if sign < 0 else config.lengths_m[axis]
        if abs(point[axis] - domain_face) > max(spacing[axis] * 1e-6, 1e-9):
            raise ValueError(f"Vent {vent.vent_id} coordinates do not lie on {vent.face}.")
        interior_point = list(point)
        interior_point[axis] = (1e-12 if sign < 0 else config.lengths_m[axis] - 1e-12)
        indices = list(_cell_for_point(interior_point, config))
        indices[axis] = boundary_index
        cell = _flat_index(indices[0], indices[1], indices[2], nx, ny)
        key = (vent.face, cell)
        if key in occupied:
            raise ValueError(f"More than one vent occupies the same boundary grid cell on {vent.face}.")
        occupied.add(key)
        other_axes = [i for i in range(3) if i != axis]
        area = spacing[other_axes[0]] * spacing[other_axes[1]]
        k = config.permeability_xyz_m2[axis]
        c_sand = k * area / (config.gas_viscosity_pa_s * (spacing[axis] / 2))
        radius = vent.diameter_m / 2
        c_pipe = math.pi * radius**4 / (8 * config.gas_viscosity_pa_s * vent.length_m)
        # Linearize entrance/exit loss about 1 m/s: dP/dQ = K*rho*v_ref/A.
        if vent.loss_coefficient > 0:
            rho_ref = 1.2
            c_pipe = 1.0 / (1.0 / c_pipe + vent.loss_coefficient * rho_ref / area)
        conductance = 1.0 / (1.0 / c_sand + 1.0 / c_pipe)
        result.setdefault(vent.vent_id, []).append((cell, conductance))
    for face in config.open_sand_faces:
        axis, boundary_index, sign = _FACE_INFO[face]
        dims = [nx, ny, nz]
        other_axes = [i for i in range(3) if i != axis]
        area = spacing[other_axes[0]] * spacing[other_axes[1]]
        k = config.permeability_xyz_m2[axis]
        conductance = k * area / (config.gas_viscosity_pa_s * (spacing[axis] / 2))
        for iz in range(nz):
            for iy in range(ny):
                for ix in range(nx):
                    indices = [ix, iy, iz]
                    if indices[axis] == boundary_index:
                        cell = _flat_index(ix, iy, iz, nx, ny)
                        result.setdefault(f"sand:{face}", []).append((cell, conductance))
    if not result:
        raise ValueError("Add at least one vent or open sand face as a pressure outlet.")
    return result


def _assemble_matrix(config: VentDistributionConfig, outlets):
    nx, ny, nz = config.cells_xyz
    dx, dy, dz = tuple(length / count for length, count in zip(config.lengths_m, config.cells_xyz))
    spacing = (dx, dy, dz)
    ks = config.permeability_xyz_m2
    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    diagonal = np.zeros(nx * ny * nz, dtype=float)
    for iz in range(nz):
        for iy in range(ny):
            for ix in range(nx):
                cell = _flat_index(ix, iy, iz, nx, ny)
                indices = (ix, iy, iz)
                for axis, limit in enumerate(config.cells_xyz):
                    if indices[axis] + 1 >= limit:
                        continue
                    neighbor_indices = list(indices)
                    neighbor_indices[axis] += 1
                    neighbor = _flat_index(*neighbor_indices, nx, ny)
                    area = math.prod(spacing[j] for j in range(3) if j != axis)
                    conductance = ks[axis] * area / (config.gas_viscosity_pa_s * spacing[axis])
                    diagonal[cell] += conductance
                    diagonal[neighbor] += conductance
                    rows.extend((cell, neighbor))
                    cols.extend((neighbor, cell))
                    vals.extend((-conductance, -conductance))
    for items in outlets.values():
        for cell, conductance in items:
            diagonal[cell] += conductance
    rows.extend(range(diagonal.size))
    cols.extend(range(diagonal.size))
    vals.extend(diagonal.tolist())
    matrix = coo_matrix((vals, (rows, cols)), shape=(diagonal.size, diagonal.size)).tocsc()
    return splu(matrix)


def solve_vent_distribution(
    config: VentDistributionConfig,
    sources: Sequence[GasSource],
    vents: Sequence[VentOutlet],
) -> VentDistributionResult:
    """Solve regional source-to-outlet flow and gauge pressure.

    Flow rates are m³/s at one consistent reference state. A separate linear
    Darcy solve is performed for each source region; their outlet fluxes sum to
    the total solution because the low-pressure model is linear.
    """
    config.validate()
    if not vents:
        raise ValueError("Provide at least one explicitly located vent outlet.")
    source_cells, source_totals = _validate_sources(sources, config)
    outlets = _outlet_conductances(config, vents)
    factor = _assemble_matrix(config, outlets)
    nx, ny, nz = config.cells_xyz
    by_region: dict[str, dict[str, float]] = {}
    pressure_total = np.zeros(nx * ny * nz, dtype=float)
    region_max: dict[str, float] = {}
    region_mean: dict[str, float] = {}
    region_margin: dict[str, float | None] = {}
    vent_total = {name: 0.0 for name in outlets}
    total_source = sum(source_totals.values())
    for region, cells in source_cells.items():
        rhs = np.zeros(nx * ny * nz, dtype=float)
        for cell, flow in cells.items():
            rhs[cell] += flow
        p = factor.solve(rhs)
        if not np.all(np.isfinite(p)) or np.min(p) < -1e-7:
            raise ArithmeticError("Pressure solve returned non-finite or materially negative gauge pressure.")
        p = np.maximum(p, 0.0)
        pressure_total += p
        source_pressure = np.asarray([p[cell] for cell in cells if cells[cell] > 0], dtype=float)
        region_max[region] = float(np.max(source_pressure)) if source_pressure.size else 0.0
        source_weights = np.asarray([cells[cell] for cell in cells if cells[cell] > 0], dtype=float)
        region_mean[region] = (float(np.average(source_pressure, weights=source_weights))
                               if source_pressure.size else 0.0)
        allowed = config.allowable_gauge_pressure_pa
        region_margin[region] = (None if allowed is None or region_max[region] <= 0
                                  else allowed / region_max[region])
        region_flows = {}
        for outlet_id, items in outlets.items():
            flow = sum(conductance * p[cell] for cell, conductance in items)
            region_flows[outlet_id] = float(flow)
            vent_total[outlet_id] += float(flow)
        by_region[region] = region_flows
    balance = sum(vent_total.values()) - total_source
    if abs(balance) > max(1e-12, total_source * 1e-7):
        raise ArithmeticError(f"Outlet/source flow balance failed: residual {balance:.6g} m³/s.")
    spacing = tuple(length / count for length, count in zip(config.lengths_m, config.cells_xyz))
    coords = tuple((np.arange(n) + 0.5) * d for n, d in zip(config.cells_xyz, spacing))
    pressure_grid = pressure_total.reshape((nz, ny, nx))
    fraction = {key: (None if total_source <= 0 else value / total_source)
                for key, value in vent_total.items()}
    return VentDistributionResult(
        pressure_pa=pressure_grid,
        cell_center_xyz_m=coords,
        region_to_vent_flow_m3_s=by_region,
        region_source_flow_m3_s=source_totals,
        region_pressure_max_pa=region_max,
        region_pressure_mean_pa=region_mean,
        region_margin=region_margin,
        vent_flow_m3_s=vent_total,
        outlet_flow_fraction=fraction,
        source_balance_error_m3_s=balance,
    )
