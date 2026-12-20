"""Structured-grid 3D research prototype for heat and water-vapour transport.

This is a research extension, not a validated mould solver. It uses a uniform
Cartesian grid in either all-sand block mode or an optional voxelized
box/cylinder/sphere-cavity mode with prescribed interface temperatures.
Pore gas is pure water vapour and local liquid/vapour equilibrium is
instantaneous. See docs/moisture_model_3d.md for limits.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from .moisture_solver_1d import R_WATER_VAPOUR
from .sparse_fv import solve_backward_euler_diffusion


def _psat_if97_array(temperature_k: np.ndarray) -> np.ndarray:
    """Vectorized IF97 Region 4 saturation pressure in Pa."""
    n1, n2 = 0.11670521452767e4, -0.72421316703206e6
    n3, n4, n5 = -0.17073846940092e2, 0.12020824702470e5, -0.32325550322333e7
    n6, n7, n8 = 0.14915108613530e2, -0.48232657361591e4, 0.40511340542057e6
    n9, n10 = -0.23855557567849, 0.65017534844798e3
    theta = temperature_k + n9 / (temperature_k - n10)
    a = theta * theta + n1 * theta + n2
    b = n3 * theta * theta + n4 * theta + n5
    c = n6 * theta * theta + n7 * theta + n8
    disc = np.maximum(0.0, b * b - 4.0 * a * c)
    return 1e6 * (2.0 * c / (-b + np.sqrt(disc))) ** 4


@dataclass(frozen=True)
class MoistureGrid3DConfig:
    """Cartesian grid, optionally containing an enclosed voxelized cavity."""

    length_x_m: float
    length_y_m: float
    length_z_m: float
    cells_x: int
    cells_y: int
    cells_z: int
    dry_bulk_density_kg_m3: float
    sand_cp_j_kgk: float
    sand_k_w_mk: float
    porosity: float
    intrinsic_permeability_m2: float
    initial_moisture_kg_per_kg_dry_sand: float
    initial_temperature_c: float
    ambient_temperature_c: float
    ambient_relative_humidity: float
    hot_face_contact_w_m2k: float
    outside_heat_transfer_w_m2k: float
    latent_heat_j_kg: float = 2_256_000.0
    vapour_viscosity_pa_s: float = 1.3e-5
    max_time_step_s: float = 0.1
    max_steps: int = 1_000_000
    cavity_bounds_m: tuple[float, float, float, float, float, float] | None = None
    cavity_shape: str = "box"
    cavity_axis: str = "z"
    open_vapour_faces: tuple[str, ...] = ("x_max", "y_min", "y_max", "z_min", "z_max")
    permeability_xyz_m2: tuple[float, float, float] | None = None
    sand_property_table: tuple[tuple[float, float, float], ...] | None = None

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.cells_z, self.cells_y, self.cells_x

    @property
    def spacing(self) -> tuple[float, float, float]:
        return (self.length_x_m / self.cells_x,
                self.length_y_m / self.cells_y,
                self.length_z_m / self.cells_z)

    def validate(self) -> None:
        positive = {
            "length_x_m": self.length_x_m, "length_y_m": self.length_y_m,
            "length_z_m": self.length_z_m,
            "dry_bulk_density_kg_m3": self.dry_bulk_density_kg_m3,
            "sand_cp_j_kgk": self.sand_cp_j_kgk, "sand_k_w_mk": self.sand_k_w_mk,
            "latent_heat_j_kg": self.latent_heat_j_kg,
            "vapour_viscosity_pa_s": self.vapour_viscosity_pa_s,
            "max_time_step_s": self.max_time_step_s,
            "hot_face_contact_w_m2k": self.hot_face_contact_w_m2k,
            "outside_heat_transfer_w_m2k": self.outside_heat_transfer_w_m2k,
        }
        if any(not math.isfinite(v) or v <= 0 for v in positive.values()):
            raise ValueError("Grid lengths, material properties, transfer coefficients, and timestep must be positive and finite.")
        cells = (self.cells_x, self.cells_y, self.cells_z)
        if any(not isinstance(v, int) or v < 2 or v > 80 for v in cells):
            raise ValueError("Each grid dimension must be an integer from 2 to 80.")
        if self.cells_x * self.cells_y * self.cells_z > 20000:
            raise ValueError("The research prototype is limited to 20,000 cells per run.")
        if not 0 < self.porosity < 1:
            raise ValueError("Porosity must be between 0 and 1.")
        if not math.isfinite(self.intrinsic_permeability_m2) or self.intrinsic_permeability_m2 < 0:
            raise ValueError("Permeability must be finite and non-negative.")
        if self.permeability_xyz_m2 is not None:
            if len(self.permeability_xyz_m2) != 3 or any(
                    not math.isfinite(value) or value < 0 for value in self.permeability_xyz_m2):
                raise ValueError("Directional permeability must contain finite, non-negative Kx, Ky, Kz values in m².")
        if self.sand_property_table is not None:
            if len(self.sand_property_table) < 2:
                raise ValueError("Temperature-dependent sand properties need at least two rows: temperature °C, Cp J/(kg·K), conductivity W/(m·K).")
            previous = -math.inf
            for row in self.sand_property_table:
                if len(row) != 3 or any(not math.isfinite(float(value)) for value in row):
                    raise ValueError("Every temperature-property row must contain three finite numeric values.")
                temp_c, cp, conductivity = map(float, row)
                if temp_c < 0 or temp_c <= previous or cp <= 0 or conductivity <= 0:
                    raise ValueError("Property-table temperatures must be non-negative and strictly increasing; Cp and conductivity must be positive.")
                previous = temp_c
        if not 0 <= self.initial_moisture_kg_per_kg_dry_sand <= 0.5:
            raise ValueError("Initial mobile moisture must be from 0 to 0.5 kg mobile water per kg dry sand.")
        if not 0 <= self.ambient_relative_humidity <= 1:
            raise ValueError("Ambient relative humidity must be between 0 and 1.")
        if any(not math.isfinite(v) or v < 0 for v in (self.initial_temperature_c, self.ambient_temperature_c)):
            raise ValueError("This model does not cover ice; initial and ambient temperatures must be non-negative.")
        if self.ambient_temperature_c > 373.946:
            raise ValueError("Ambient temperature exceeds the IF97 range used for relative-humidity conversion.")
        if not isinstance(self.max_steps, int) or self.max_steps < 1:
            raise ValueError("max_steps must be a positive integer.")
        allowed = {"x_min", "x_max", "y_min", "y_max", "z_min", "z_max"}
        if len(set(self.open_vapour_faces)) != len(self.open_vapour_faces) or not set(self.open_vapour_faces) <= allowed:
            raise ValueError("open_vapour_faces contains an unknown or repeated face.")
        if "x_min" in self.open_vapour_faces and self.cavity_bounds_m is None:
            raise ValueError("x_min is the prescribed hot face and is gas-tight in this prototype.")
        if self.cavity_shape not in {"box", "cylinder", "sphere"}:
            raise ValueError("cavity_shape must be box, cylinder, or sphere.")
        if self.cavity_axis not in {"x", "y", "z"}:
            raise ValueError("cavity_axis must be x, y, or z.")
        if self.cavity_bounds_m is None and (self.cavity_shape != "box" or self.cavity_axis != "z"):
            raise ValueError("Cavity shape and axis options require cavity_bounds_m; default to box/z when no cavity is used.")
        if self.cavity_bounds_m is not None:
            if len(self.cavity_bounds_m) != 6 or any(not math.isfinite(v) for v in self.cavity_bounds_m):
                raise ValueError("Cavity bounds must be six finite values: xmin,xmax,ymin,ymax,zmin,zmax in metres.")
            x0, x1, y0, y1, z0, z1 = self.cavity_bounds_m
            if not (0 < x0 < x1 < self.length_x_m and 0 < y0 < y1 < self.length_y_m and 0 < z0 < z1 < self.length_z_m):
                raise ValueError("The cavity bounding box must be fully enclosed inside the mould block with positive clearance on all six sides.")
            cavity_lengths = (x1-x0, y1-y0, z1-z0)
            if self.cavity_shape == "cylinder":
                radial = [cavity_lengths[index] for index, axis in enumerate("xyz") if axis != self.cavity_axis]
                if abs(radial[0]-radial[1]) > 1e-6 * max(radial):
                    raise ValueError("A cylindrical cavity requires equal bounding-box diameters on both radial axes.")
            if self.cavity_shape == "sphere" and max(cavity_lengths)-min(cavity_lengths) > 1e-6 * max(cavity_lengths):
                raise ValueError("A spherical cavity requires equal bounding-box dimensions on all axes.")


@dataclass(frozen=True)
class MoistureGrid3DResult:
    times_s: np.ndarray
    temperature_c: np.ndarray
    liquid_water_kg_m3: np.ndarray
    vapour_water_kg_m3: np.ndarray
    vapour_partial_pressure_pa: np.ndarray
    evaporation_kg_m3_s: np.ndarray
    condensation_kg_m3_s: np.ndarray
    cumulative_vented_kg: float
    cavity_exchange_rate_kg_s: np.ndarray
    cumulative_cavity_exchange_kg: float
    cavity_pressure_history_pa: np.ndarray | None
    initial_water_kg: float
    final_water_kg: float
    water_balance_error_kg: float
    initial_energy_j: float
    final_energy_j: float
    net_boundary_heat_j: float
    vented_latent_energy_j: float
    energy_balance_error_j: float
    internal_steps: int
    rejected_transport_trials: int
    grid_shape: tuple[int, int, int]
    lengths_m: tuple[float, float, float]
    sand_mask: np.ndarray
    config: MoistureGrid3DConfig
    richards_coupled: bool = False
    richards_internal_steps: int = 0


def integrate_moisture_regions(result: MoistureGrid3DResult, regions_m: dict[str, tuple[float, float, float, float, float, float]]):
    """Integrate cellwise evaporation/condensation over axis-aligned sand ROIs.

    Region bounds are xmin,xmax,ymin,ymax,zmin,zmax in metres. Cell-centre
    inclusion matches the solver's Cartesian control volumes. Returns gross
    evaporation and condensation rates separately in kg/s; these are model
    source terms, not validated vented-steam rates. Frame zero is initialized
    to zero; later rows are interval averages over the immediately preceding
    pair of saved output times.
    """
    if not regions_m:
        raise ValueError("Provide at least one named region.")
    nz,ny,nx=result.grid_shape
    dx,dy,dz=(result.lengths_m[0]/nx,result.lengths_m[1]/ny,result.lengths_m[2]/nz)
    x=(np.arange(nx)+.5)*dx; y=(np.arange(ny)+.5)*dy; z=(np.arange(nz)+.5)*dz
    xx=x[None,None,:]; yy=y[None,:,None]; zz=z[:,None,None]
    cell_volume=dx*dy*dz
    masks={"TOTAL":result.sand_mask.copy()}
    normalized_names=set()
    for name,bounds in regions_m.items():
        clean_name=str(name).strip()
        if not clean_name or clean_name.upper()=="TOTAL":
            raise ValueError("Region names must be non-empty and cannot be TOTAL.")
        if clean_name in normalized_names:
            raise ValueError(f"Region name {clean_name!r} is repeated after trimming whitespace.")
        normalized_names.add(clean_name)
        if len(bounds)!=6 or any(not math.isfinite(float(v)) for v in bounds):
            raise ValueError(f"Region {name!r} needs six finite bounds in metres.")
        x0,x1,y0,y1,z0,z1=map(float,bounds)
        if not (x1>x0 and y1>y0 and z1>z0):
            raise ValueError(f"Region {name!r} maxima must exceed minima.")
        lx,ly,lz=result.lengths_m
        if x0<0 or y0<0 or z0<0 or x1>lx or y1>ly or z1>lz:
            raise ValueError(f"Region {name!r} bounds must remain inside the model block (0..{lx:g}, 0..{ly:g}, 0..{lz:g} m).")
        mask=result.sand_mask & (xx>=x0)&(xx<x1)&(yy>=y0)&(yy<y1)&(zz>=z0)&(zz<z1)
        if not np.any(mask):
            raise ValueError(f"Region {name!r} contains no sand cell centres; check its coordinates, resolution, or cavity overlap.")
        masks[clean_name]=mask
    rows=[]
    for frame,time_s in enumerate(result.times_s):
        interval_s=0.0 if frame==0 else float(time_s-result.times_s[frame-1])
        interval_start=float(time_s) if frame==0 else float(result.times_s[frame-1])
        for name,mask in masks.items():
            evap=float(np.sum(result.evaporation_kg_m3_s[frame][mask])*cell_volume)
            cond=float(np.sum(result.condensation_kg_m3_s[frame][mask])*cell_volume)
            temp=result.temperature_c[frame][mask]
            pressure=result.vapour_partial_pressure_pa[frame][mask]
            liquid_mass=float(np.sum(result.liquid_water_kg_m3[frame][mask])*cell_volume)
            vapour_mass=float(np.sum(result.vapour_water_kg_m3[frame][mask])*cell_volume)
            rows.append({"time_s":float(time_s),"interval_start_s":interval_start,
                         "interval_end_s":float(time_s),"interval_duration_s":interval_s,
                         "state_time_basis":"snapshot_at_time_s",
                         "rate_basis":"initial_zero" if frame==0 else "average_over_previous_output_interval",
                         "region":name,"sand_cells":int(mask.sum()),
                         "mean_temperature_c":float(np.mean(temp)),"maximum_temperature_c":float(np.max(temp)),
                         "maximum_vapour_pressure_pa":float(np.max(pressure)),
                         "liquid_water_inventory_kg":liquid_mass,"vapour_water_inventory_kg":vapour_mass,
                         "gross_evaporation_kg_s":evap,"gross_condensation_kg_s":cond,
                         "net_phase_transfer_to_vapour_kg_s":evap-cond,
                         "gross_evaporation_interval_kg":evap*interval_s,
                         "gross_condensation_interval_kg":cond*interval_s,
                         "net_phase_transfer_interval_kg":(evap-cond)*interval_s})
    return rows


def _sand_cp_k(config: MoistureGrid3DConfig, temperature_c: np.ndarray):
    if config.sand_property_table is None:
        return (np.full_like(temperature_c, config.sand_cp_j_kgk, dtype=float),
                np.full_like(temperature_c, config.sand_k_w_mk, dtype=float))
    table = np.asarray(config.sand_property_table, dtype=float)
    return (np.interp(temperature_c, table[:, 0], table[:, 1]),
            np.interp(temperature_c, table[:, 0], table[:, 2]))


def _sensible_energy_density(config: MoistureGrid3DConfig, temperature_c: np.ndarray) -> np.ndarray:
    """Dry-sand sensible energy density with piecewise-linear Cp(T).

    Cp is held at its nearest endpoint outside the measured table range. The
    reference is 0 K; the extension from 0 K to 0 °C uses the first tabulated
    Cp, making the convention explicit and thermodynamically consistent.
    """
    if config.sand_property_table is None:
        return config.dry_bulk_density_kg_m3 * config.sand_cp_j_kgk * (temperature_c + 273.15)
    table = np.asarray(config.sand_property_table, dtype=float)
    temp = np.asarray(temperature_c, dtype=float)
    cp0 = table[0, 1]
    integral = cp0 * (273.15 + np.minimum(temp, table[0, 0]))
    for left, right in zip(table[:-1], table[1:]):
        t0, cp_left = left[0], left[1]
        t1, cp_right = right[0], right[1]
        span = np.clip(temp - t0, 0.0, t1 - t0)
        slope = (cp_right - cp_left) / (t1 - t0)
        integral += cp_left * span + 0.5 * slope * span * span
    integral += table[-1, 1] * np.maximum(temp - table[-1, 0], 0.0)
    return config.dry_bulk_density_kg_m3 * integral


def _temperature_from_sensible_energy(config: MoistureGrid3DConfig, energy_density: np.ndarray) -> np.ndarray:
    target = np.asarray(energy_density, dtype=float)
    low = np.zeros_like(target)
    zero_energy = _sensible_energy_density(config, low)
    if np.any(target < zero_energy - 1e-8):
        raise ArithmeticError("Thermal update would cool sand below 0 °C; this prototype does not model ice.")
    high = np.maximum(1.0, np.asarray(config.sand_property_table[-1][0] if config.sand_property_table else 0.0) + 1.0)
    high = np.full_like(target, high, dtype=float)
    for _ in range(40):
        too_low = _sensible_energy_density(config, high) < target
        if not np.any(too_low):
            break
        high = np.where(too_low, high * 2.0, high)
    else:
        raise ArithmeticError("Could not bracket temperature from sensible enthalpy.")
    for _ in range(52):
        mid = 0.5 * (low + high)
        below = _sensible_energy_density(config, mid) < target
        low = np.where(below, mid, low)
        high = np.where(below, high, mid)
    return 0.5 * (low + high)


def _equilibrate_fields(t_c: np.ndarray, liquid: np.ndarray, vapour: np.ndarray,
                        config: MoistureGrid3DConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local bisection conserving total water and sensible-plus-latent energy."""
    total = liquid + vapour
    t0 = t_c + 273.15
    sensible_initial = _sensible_energy_density(config, t_c)
    target = sensible_initial + config.latent_heat_j_kg * vapour
    cp_min = min(config.sand_cp_j_kgk, *(row[1] for row in config.sand_property_table)) if config.sand_property_table else config.sand_cp_j_kgk
    span = config.latent_heat_j_kg * total / (config.dry_bulk_density_kg_m3 * cp_min)
    low = np.maximum(0.0, t_c - span - 1.0) + 273.15
    high = t0 + span + 1.0

    def vapor_at(temp_k: np.ndarray) -> np.ndarray:
        safe_t = np.clip(temp_k, 273.15, 647.096)
        sat = config.porosity * _psat_if97_array(safe_t) / (R_WATER_VAPOUR * safe_t)
        result = np.minimum(total, sat)
        return np.where(temp_k >= 647.096, total, result)

    low_residual = _sensible_energy_density(config, low - 273.15) + config.latent_heat_j_kg * vapor_at(low) - target
    high_residual = _sensible_energy_density(config, high - 273.15) + config.latent_heat_j_kg * vapor_at(high) - target
    if np.any(low_residual > 1e-6) or np.any(high_residual < -1e-6):
        raise ArithmeticError("Local phase equilibrium would require a temperature outside the no-ice model range.")
    for _ in range(52):
        mid = 0.5 * (low + high)
        residual = _sensible_energy_density(config, mid - 273.15) + config.latent_heat_j_kg * vapor_at(mid) - target
        high = np.where(residual > 0, mid, high)
        low = np.where(residual <= 0, mid, low)
    t_new_k = 0.5 * (low + high)
    vapor_new = vapor_at(t_new_k)
    liquid_new = np.maximum(0.0, total - vapor_new)
    return t_new_k - 273.15, liquid_new, vapor_new


def simulate_moisture_grid_3d_explicit(
    boundary_times_s: Sequence[float],
    hot_face_temperatures_c: Sequence[float] | dict[str, np.ndarray],
    config: MoistureGrid3DConfig,
    cavity_vapour_pressure_pa: Sequence[float] | None = None,
) -> MoistureGrid3DResult:
    """Simulate a 3D sand grid with an external hot face or voxelized cavity.

    Snapshot arrays have shape ``(time, z, y, x)``. Each boundary timestamp
    is saved. Positive cumulative venting means outward water-vapour mass.
    """
    config.validate()
    times = np.asarray(boundary_times_s, dtype=float)
    wall_names = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
    spatial_wall_boundary = isinstance(hot_face_temperatures_c, dict)
    if spatial_wall_boundary:
        if set(hot_face_temperatures_c) != set(wall_names):
            raise ValueError("Spatial cavity boundary must define exactly x_min,x_max,y_min,y_max,z_min,z_max wall fields.")
        wall_shapes = {
            "x_min": (times.size, config.cells_z, config.cells_y),
            "x_max": (times.size, config.cells_z, config.cells_y),
            "y_min": (times.size, config.cells_z, config.cells_x),
            "y_max": (times.size, config.cells_z, config.cells_x),
            "z_min": (times.size, config.cells_y, config.cells_x),
            "z_max": (times.size, config.cells_y, config.cells_x),
        }
        wall_fields = {name: np.asarray(hot_face_temperatures_c[name], dtype=float) for name in wall_names}
        for name, expected_shape in wall_shapes.items():
            if wall_fields[name].shape != expected_shape:
                raise ValueError(f"Spatial wall {name} needs shape {expected_shape}, got {wall_fields[name].shape}.")
        if any(not np.all(np.isfinite(value)) for value in wall_fields.values()):
            raise ValueError("Spatial cavity wall temperatures must be finite.")
        if any(np.any(value < 0) for value in wall_fields.values()):
            raise ValueError("The prototype does not model ice; cavity wall temperatures must be non-negative.")
        hot_t = None
    else:
        hot_t = np.asarray(hot_face_temperatures_c, dtype=float)
        wall_fields = None
    if times.ndim != 1 or times.size < 2:
        raise ValueError("Provide at least two hot-face time samples.")
    scalar_boundary = not spatial_wall_boundary and hot_t.shape == times.shape
    six_wall_boundary = not spatial_wall_boundary and hot_t.shape == (times.size, 6)
    spatial_shape = (times.size, config.cells_z, config.cells_y)
    if not spatial_wall_boundary and not scalar_boundary and not six_wall_boundary and hot_t.shape != spatial_shape:
        raise ValueError(f"Temperatures must be one value per time, six cavity-wall values per time, or a time/z/y field with shape {spatial_shape}.")
    if not np.all(np.isfinite(times)) or (hot_t is not None and not np.all(np.isfinite(hot_t))):
        raise ValueError("Boundary times and temperatures must be finite.")
    if np.any(np.diff(times) <= 0):
        raise ValueError("Boundary times must be strictly increasing in seconds.")
    if hot_t is not None and np.any(hot_t < 0):
        raise ValueError("The prototype does not model ice; hot-face temperatures must be non-negative.")
    cavity_mode = config.cavity_bounds_m is not None
    cavity_pressure_history = None
    if cavity_vapour_pressure_pa is not None:
        cavity_pressure_history = np.asarray(cavity_vapour_pressure_pa, dtype=float)
        if not cavity_mode:
            raise ValueError("A cavity vapour-pressure history requires cavity mode.")
        if cavity_pressure_history.shape != times.shape or not np.all(np.isfinite(cavity_pressure_history)) or np.any(cavity_pressure_history < 0):
            raise ValueError("Cavity water-vapour pressure must provide one finite, non-negative pressure in Pa for every boundary time. Supply vapour partial pressure; total pressure including air is unsupported by the pure-steam model.")
    if cavity_mode and not (scalar_boundary or six_wall_boundary or spatial_wall_boundary):
        raise ValueError("Cavity mode accepts a scalar history shared by the interface, six directional histories, or (for box cavities only) six spatial wall fields.")
    if spatial_wall_boundary and not cavity_mode:
        raise ValueError("Spatial cavity wall histories require cavity mode.")
    if six_wall_boundary and not cavity_mode:
        raise ValueError("Six-direction cavity temperature histories require cavity mode.")
    if spatial_wall_boundary and config.cavity_shape != "box":
        raise ValueError("Six spatially mapped cavity wall fields currently require a box cavity; curved cavity mapping is not implemented.")
    estimated_output_bytes = config.cells_x * config.cells_y * config.cells_z * times.size * 6 * 8
    if estimated_output_bytes > 256 * 1024 * 1024:
        raise ValueError("Saved 3D fields would exceed the 256 MiB prototype memory limit; reduce grid cells or output timestamps.")

    dx, dy, dz = config.spacing
    cell_volume = dx * dy * dz
    property_table = np.asarray(config.sand_property_table, dtype=float) if config.sand_property_table is not None else None
    cp_min = min(config.sand_cp_j_kgk, float(np.min(property_table[:, 1]))) if property_table is not None else config.sand_cp_j_kgk
    k_min = min(config.sand_k_w_mk, float(np.min(property_table[:, 2]))) if property_table is not None else config.sand_k_w_mk
    k_max = max(config.sand_k_w_mk, float(np.max(property_table[:, 2]))) if property_table is not None else config.sand_k_w_mk
    rho_cp_min = config.dry_bulk_density_kg_m3 * cp_min
    thermal_diffusivity = k_max / rho_cp_min
    dt_diff = 0.40 / (thermal_diffusivity * (1.0 / dx**2 + 1.0 / dy**2 + 1.0 / dz**2))
    ambient_k = config.ambient_temperature_c + 273.15
    ambient_pv = config.ambient_relative_humidity * float(_psat_if97_array(np.asarray(ambient_k)))

    shape = config.shape
    if cavity_mode:
        x0, x1, y0, y1, z0, z1 = config.cavity_bounds_m
        xc = (np.arange(config.cells_x) + 0.5) * dx
        yc = (np.arange(config.cells_y) + 0.5) * dy
        zc = (np.arange(config.cells_z) + 0.5) * dz
        xg, yg, zg = xc[None, None, :], yc[None, :, None], zc[:, None, None]
        inside_bounds = ((zg >= z0) & (zg < z1) &
                         (yg >= y0) & (yg < y1) &
                         (xg >= x0) & (xg < x1))
        if config.cavity_shape == "box":
            cavity = inside_bounds
        elif config.cavity_shape == "cylinder":
            centers = ((x0+x1)/2, (y0+y1)/2, (z0+z1)/2)
            bounds = ((x0,x1),(y0,y1),(z0,z1))
            radial_axes = [index for index, axis in enumerate("xyz") if axis != config.cavity_axis]
            coordinates = (xg, yg, zg)
            radial_center = [centers[index] for index in radial_axes]
            radius = (bounds[radial_axes[0]][1]-bounds[radial_axes[0]][0])/2
            radial_distance_squared = sum(
                (coordinates[index]-radial_center[position])**2
                for position,index in enumerate(radial_axes))
            cavity = inside_bounds & (radial_distance_squared <= radius**2)
        else:
            cx, cy, cz = (x0+x1)/2, (y0+y1)/2, (z0+z1)/2
            radius = (x1-x0)/2
            cavity = inside_bounds & ((xg-cx)**2 + (yg-cy)**2 + (zg-cz)**2 <= radius**2)
        sand_mask = ~cavity
        if not np.any(cavity) or not np.any(sand_mask):
            raise ValueError("Cavity shape contains no grid-cell centres, or leaves no sand cells; adjust the mould grid, cavity shape, or bounds.")
    else:
        sand_mask = np.ones(shape, dtype=bool)
    temperature = np.full(shape, config.initial_temperature_c, dtype=float)
    liquid = np.where(sand_mask, config.dry_bulk_density_kg_m3 * config.initial_moisture_kg_per_kg_dry_sand, 0.0)
    initial_vapor = config.porosity * ambient_pv / (R_WATER_VAPOUR * (config.initial_temperature_c + 273.15))
    vapor = np.where(sand_mask, initial_vapor, 0.0)
    initial_water = float(np.sum((liquid + vapor)[sand_mask]) * cell_volume)
    initial_energy = float(np.sum((_sensible_energy_density(config, temperature) + config.latent_heat_j_kg * vapor)[sand_mask]) * cell_volume)
    total_vented = 0.0
    total_cavity_exchange = 0.0
    total_heat = 0.0
    steps = 0
    rejected_transport_trials = 0

    history_shape = (times.size,) + shape
    temp_frames = np.empty(history_shape, dtype=float)
    liquid_frames = np.empty(history_shape, dtype=float)
    vapor_frames = np.empty(history_shape, dtype=float)
    pressure_frames = np.empty(history_shape, dtype=float)
    evaporation_frames = np.zeros(history_shape, dtype=float)
    condensation_frames = np.zeros(history_shape, dtype=float)
    cavity_exchange_frames = np.zeros(times.size, dtype=float)
    temp_frames[0] = temperature
    liquid_frames[0] = liquid
    vapor_frames[0] = vapor
    pressure_frames[0] = vapor * R_WATER_VAPOUR * (temperature + 273.15) / config.porosity
    for field in (temp_frames, liquid_frames, vapor_frames, pressure_frames,
                  evaporation_frames, condensation_frames):
        field[0, ~sand_mask] = np.nan
    face_axes = {
        "x_min": (2, "low", dx, dy * dz), "x_max": (2, "high", dx, dy * dz),
        "y_min": (1, "low", dy, dx * dz), "y_max": (1, "high", dy, dx * dz),
        "z_min": (0, "low", dz, dx * dy), "z_max": (0, "high", dz, dx * dy),
    }
    open_faces = set(config.open_vapour_faces)
    permeability_by_array_axis = {
        2: config.permeability_xyz_m2[0] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
        1: config.permeability_xyz_m2[1] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
        0: config.permeability_xyz_m2[2] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
    }
    h_hot_eff = 1.0 / (1.0 / config.hot_face_contact_w_m2k + dx / (2.0 * k_max))
    outside_h = config.outside_heat_transfer_w_m2k
    if cavity_mode:
        max_face_area = max(dx * dy, dx * dz, dy * dz)
        max_h_hot_eff = max(1.0 / (1.0 / config.hot_face_contact_w_m2k + d / (2.0 * k_max)) for d in (dx, dy, dz))
        # Conservatively allow a cell to meet several cavity and exterior faces
        # when a thin mould wall is represented on a coarse grid.
        max_boundary_conductance = 6.0 * max_face_area * (max_h_hot_eff + outside_h)
    else:
        max_boundary_conductance = (
            h_hot_eff * dy * dz + outside_h * (dy * dz + 2.0 * dx * dz + 2.0 * dx * dy)
        )
    dt_boundary = 0.40 * rho_cp_min * cell_volume / max_boundary_conductance

    def interpolate(time_s: float, seg: int):
        f = min(1.0, max(0.0, (time_s - times[seg]) / (times[seg + 1] - times[seg])))
        if spatial_wall_boundary:
            # Carry only the segment and interpolation fraction here; build
            # wall arrays lazily for the axis currently being updated.
            return (seg, f)
        return hot_t[seg] + f * (hot_t[seg + 1] - hot_t[seg])

    def interpolate_cavity_pressure(time_s: float, seg: int) -> float:
        if cavity_pressure_history is None:
            return 0.0
        f = min(1.0, max(0.0, (time_s - times[seg]) / (times[seg + 1] - times[seg])))
        return float(cavity_pressure_history[seg] + f * (cavity_pressure_history[seg + 1] - cavity_pressure_history[seg]))

    for seg in range(times.size - 1):
        segment_dt = float(times[seg + 1] - times[seg])
        evaporated_this_interval = np.zeros(shape, dtype=float)
        condensed_this_interval = np.zeros(shape, dtype=float)
        cavity_exchange_this_interval = 0.0
        base_dt = min(config.max_time_step_s, dt_diff, dt_boundary)
        elapsed = 0.0
        time_tolerance = max(1e-15, segment_dt * 1e-14)
        while segment_dt - elapsed > time_tolerance:
            if steps >= config.max_steps:
                raise ValueError(f"Run exceeds max_steps={config.max_steps:,}; reduce mesh density, boundary output interval, or permeability.")
            dt = min(base_dt, segment_dt - elapsed)
            old_t = temperature.copy()
            heat_rate = np.zeros(shape, dtype=float)  # W/m3, positive into cell
            boundary_heat_rate = 0.0
            t_boundary = interpolate(float(times[seg] + elapsed + dt), seg)
            p_cavity = interpolate_cavity_pressure(float(times[seg] + elapsed + dt), seg)

            # Internal face conduction. Array order is z,y,x.
            for axis, spacing in ((2, dx), (1, dy), (0, dz)):
                lo = [slice(None)] * 3
                hi = [slice(None)] * 3
                lo[axis], hi[axis] = slice(None, -1), slice(1, None)
                lo_t, hi_t = tuple(lo), tuple(hi)
                active_pair = sand_mask[lo_t] & sand_mask[hi_t]
                _cp_lo, k_lo = _sand_cp_k(config, old_t[lo_t])
                _cp_hi, k_hi = _sand_cp_k(config, old_t[hi_t])
                k_face = 2.0 * k_lo * k_hi / np.maximum(k_lo + k_hi, 1e-300)
                q = np.where(active_pair, -k_face * (old_t[hi_t] - old_t[lo_t]) / spacing, 0.0)
                heat_rate[lo_t] -= q / spacing
                heat_rate[hi_t] += q / spacing

                if cavity_mode:
                    face_area = cell_volume / spacing
                    lo_sand = sand_mask[lo_t] & ~sand_mask[hi_t]
                    hi_sand = ~sand_mask[lo_t] & sand_mask[hi_t]
                    _cp_lo, k_lo = _sand_cp_k(config, old_t[lo_t])
                    _cp_hi, k_hi = _sand_cp_k(config, old_t[hi_t])
                    interface_h_lo = 1.0 / (1.0 / config.hot_face_contact_w_m2k + spacing / (2.0 * k_lo))
                    interface_h_hi = 1.0 / (1.0 / config.hot_face_contact_w_m2k + spacing / (2.0 * k_hi))
                    wall_lo, wall_hi = ((0, 1) if axis == 2 else (2, 3) if axis == 1 else (4, 5))
                    if spatial_wall_boundary:
                        boundary_segment, boundary_fraction = t_boundary
                        if axis == 2:
                            lo_field, hi_field = "x_min", "x_max"
                            temp_lo = (wall_fields[lo_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[lo_field][boundary_segment + 1] - wall_fields[lo_field][boundary_segment]))[:, :, None]
                            temp_hi = (wall_fields[hi_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[hi_field][boundary_segment + 1] - wall_fields[hi_field][boundary_segment]))[:, :, None]
                        elif axis == 1:
                            lo_field, hi_field = "y_min", "y_max"
                            temp_lo = (wall_fields[lo_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[lo_field][boundary_segment + 1] - wall_fields[lo_field][boundary_segment]))[:, None, :]
                            temp_hi = (wall_fields[hi_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[hi_field][boundary_segment + 1] - wall_fields[hi_field][boundary_segment]))[:, None, :]
                        else:
                            lo_field, hi_field = "z_min", "z_max"
                            temp_lo = (wall_fields[lo_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[lo_field][boundary_segment + 1] - wall_fields[lo_field][boundary_segment]))[None, :, :]
                            temp_hi = (wall_fields[hi_field][boundary_segment] + boundary_fraction *
                                       (wall_fields[hi_field][boundary_segment + 1] - wall_fields[hi_field][boundary_segment]))[None, :, :]
                    else:
                        temp_lo = t_boundary if scalar_boundary else t_boundary[wall_lo]
                        temp_hi = t_boundary if scalar_boundary else t_boundary[wall_hi]
                    q_lo = interface_h_lo * (temp_lo - old_t[lo_t])
                    q_hi = interface_h_hi * (temp_hi - old_t[hi_t])
                    heat_rate[lo_t] += np.where(lo_sand, q_lo / spacing, 0.0)
                    heat_rate[hi_t] += np.where(hi_sand, q_hi / spacing, 0.0)
                    boundary_heat_rate += float(np.sum(np.where(lo_sand, q_lo, 0.0)) * face_area)
                    boundary_heat_rate += float(np.sum(np.where(hi_sand, q_hi, 0.0)) * face_area)

            if not cavity_mode:
                _cp_hot, k_hot = _sand_cp_k(config, old_t[:, :, 0])
                h_hot_local = 1.0 / (1.0 / config.hot_face_contact_w_m2k + dx / (2.0 * k_hot))
                q_hot_in = h_hot_local * (t_boundary - old_t[:, :, 0])
                heat_rate[:, :, 0] += q_hot_in / dx
                boundary_heat_rate += float(np.sum(q_hot_in) * dy * dz)

            # Convective heat exchange on the five exterior faces other than x-min.
            for face, (axis, side, spacing, area) in face_axes.items():
                if face == "x_min" and not cavity_mode:
                    continue
                idx = [slice(None)] * 3
                idx[axis] = 0 if side == "low" else -1
                idx = tuple(idx)
                surface_t = old_t[idx]
                # q is positive in the +axis direction.
                q = -outside_h * (surface_t - config.ambient_temperature_c) if side == "low" else outside_h * (surface_t - config.ambient_temperature_c)
                q = np.where(sand_mask[idx], q, 0.0)
                heat_rate[idx] += (q / spacing if side == "low" else -q / spacing)
                boundary_heat_rate += float(np.sum(q) * area) if side == "low" else -float(np.sum(q) * area)

            if config.sand_property_table is None:
                temperature = old_t + dt * heat_rate / (config.dry_bulk_density_kg_m3 * config.sand_cp_j_kgk)
            else:
                sensible_before = _sensible_energy_density(config, old_t)
                temperature = _temperature_from_sensible_energy(config, sensible_before + dt * heat_rate)
            if not np.all(np.isfinite(temperature)) or float(np.min(temperature)) < 0:
                raise ArithmeticError("Thermal update produced an invalid temperature; reduce the timestep or review properties.")

            # Build oriented Darcy mass fluxes. For each axis, flux is positive
            # along +x/+y/+z; interior face flux is conservative by construction.
            pressure = vapor * R_WATER_VAPOUR * (temperature + 273.15) / config.porosity
            gas_density = pressure / (R_WATER_VAPOUR * (temperature + 273.15))
            mass_rate = np.zeros(shape, dtype=float)
            outgoing = np.zeros(shape, dtype=float)
            boundary_vent_rate = 0.0
            boundary_cavity_exchange_rate = 0.0
            for axis, spacing in ((2, dx), (1, dy), (0, dz)):
                lo = [slice(None)] * 3
                hi = [slice(None)] * 3
                lo[axis], hi[axis] = slice(None, -1), slice(1, None)
                lo_t, hi_t = tuple(lo), tuple(hi)
                rho_face = 0.5 * (gas_density[lo_t] + gas_density[hi_t])
                active_pair = sand_mask[lo_t] & sand_mask[hi_t]
                permeability = permeability_by_array_axis[axis]
                q = np.where(active_pair, -(permeability / config.vapour_viscosity_pa_s) * rho_face * (pressure[hi_t] - pressure[lo_t]) / spacing, 0.0)
                mass_rate[lo_t] -= q / spacing
                mass_rate[hi_t] += q / spacing
                amount = np.abs(q) / spacing
                outgoing[lo_t] += np.where(q > 0, amount, 0.0)
                outgoing[hi_t] += np.where(q < 0, amount, 0.0)

                if cavity_pressure_history is not None:
                    lo_sand = sand_mask[lo_t] & ~sand_mask[hi_t]
                    hi_sand = ~sand_mask[lo_t] & sand_mask[hi_t]
                    # The imposed cavity pressure is applied at the cavity-side
                    # face. The sand half-cell provides the porous resistance.
                    rho_sand_face = np.where(lo_sand, gas_density[lo_t], gas_density[hi_t])
                    j_to_cavity = -(permeability / config.vapour_viscosity_pa_s) * rho_sand_face * (p_cavity - pressure[lo_t]) / (0.5 * spacing)
                    j_from_cavity = -(permeability / config.vapour_viscosity_pa_s) * rho_sand_face * (pressure[hi_t] - p_cavity) / (0.5 * spacing)
                    # Positive q follows +axis. Positive exchange is sand -> cavity.
                    q_interface = np.where(lo_sand, j_to_cavity, np.where(hi_sand, j_from_cavity, 0.0))
                    mass_rate[lo_t] -= np.where(lo_sand, q_interface / spacing, 0.0)
                    mass_rate[hi_t] += np.where(hi_sand, q_interface / spacing, 0.0)
                    outgoing[lo_t] += np.where(lo_sand & (q_interface > 0), q_interface / spacing, 0.0)
                    outgoing[hi_t] += np.where(hi_sand & (q_interface < 0), -q_interface / spacing, 0.0)
                    boundary_cavity_exchange_rate += float(np.sum(np.where(lo_sand, q_interface, np.where(hi_sand, -q_interface, 0.0))) * (cell_volume / spacing))

            for face, (axis, side, spacing, area) in face_axes.items():
                if face not in open_faces:
                    continue
                idx = [slice(None)] * 3
                idx[axis] = 0 if side == "low" else -1
                idx = tuple(idx)
                rho_surface = gas_density[idx]
                # Positive outward-normal mass flux.
                permeability = permeability_by_array_axis[axis]
                j_out = -(permeability / config.vapour_viscosity_pa_s) * rho_surface * (ambient_pv - pressure[idx]) / (spacing * 0.5)
                j_out = np.where(sand_mask[idx], j_out, 0.0)
                q_axis = -j_out if side == "low" else j_out
                mass_rate[idx] += q_axis / spacing if side == "low" else -q_axis / spacing
                outgoing[idx] += np.maximum(j_out, 0.0) / spacing
                boundary_vent_rate += float(np.sum(j_out) * area)

            mobile = np.maximum(vapor, 1e-18)
            out_fraction = float(np.max(outgoing * dt / mobile))
            if out_fraction > 0.35:
                # Retry the same physical interval from its saved state with a
                # smaller step. No flux is clipped and no heat/water totals are
                # committed until the transport criterion is met.
                temperature = old_t
                rejected_transport_trials += 1
                dt *= 0.5
                if dt <= max(1e-15, segment_dt * 1e-12):
                    raise ValueError(
                        f"Vapour transport could not meet the 0.35 outflow limit (trial fraction {out_fraction:.3g}); "
                        "review permeability, porosity, timestep, and boundary conditions.")
                # `base_dt` is lowered so subsequent steps do not repeat the
                # same rejected trial under similar transport conditions.
                base_dt = min(base_dt, dt)
                continue
            total_heat += boundary_heat_rate * dt
            vapor += dt * mass_rate
            if float(np.min(vapor)) < -1e-10:
                raise ArithmeticError("Vapour transport produced negative inventory; reduce timestep.")
            vapor = np.maximum(vapor, 0.0)
            total_vented += boundary_vent_rate * dt
            cavity_exchange_this_interval += boundary_cavity_exchange_rate * dt

            previous_liquid = liquid
            eq_t, eq_l, eq_v = _equilibrate_fields(
                temperature[sand_mask], liquid[sand_mask], vapor[sand_mask], config)
            temperature[sand_mask], liquid[sand_mask], vapor[sand_mask] = eq_t, eq_l, eq_v
            liquid_change = liquid - previous_liquid
            evaporated_this_interval += np.maximum(-liquid_change, 0.0)
            condensed_this_interval += np.maximum(liquid_change, 0.0)
            steps += 1
            elapsed += dt
        # Close any floating-point remainder at the known output timestamp.
        elapsed = segment_dt

        frame = seg + 1
        temp_frames[frame] = temperature
        liquid_frames[frame] = liquid
        vapor_frames[frame] = vapor
        pressure_frames[frame] = vapor * R_WATER_VAPOUR * (temperature + 273.15) / config.porosity
        evaporation_frames[frame] = evaporated_this_interval / segment_dt
        condensation_frames[frame] = condensed_this_interval / segment_dt
        cavity_exchange_frames[frame] = cavity_exchange_this_interval / segment_dt
        total_cavity_exchange += cavity_exchange_this_interval
        for field in (temp_frames, liquid_frames, vapor_frames, pressure_frames,
                      evaporation_frames, condensation_frames):
            field[frame, ~sand_mask] = np.nan

    final_water = float(np.sum((liquid + vapor)[sand_mask]) * cell_volume)
    final_energy = float(np.sum((_sensible_energy_density(config, temperature) + config.latent_heat_j_kg * vapor)[sand_mask]) * cell_volume)
    vented_latent = config.latent_heat_j_kg * total_vented
    return MoistureGrid3DResult(
        times_s=times.copy(), temperature_c=temp_frames,
        liquid_water_kg_m3=liquid_frames, vapour_water_kg_m3=vapor_frames,
        vapour_partial_pressure_pa=pressure_frames, cumulative_vented_kg=total_vented,
        evaporation_kg_m3_s=evaporation_frames,
        condensation_kg_m3_s=condensation_frames,
        initial_water_kg=initial_water, final_water_kg=final_water,
        water_balance_error_kg=final_water + total_vented + total_cavity_exchange - initial_water,
        initial_energy_j=initial_energy, final_energy_j=final_energy,
        net_boundary_heat_j=total_heat, vented_latent_energy_j=vented_latent,
        energy_balance_error_j=final_energy - initial_energy - total_heat + config.latent_heat_j_kg * (total_vented + total_cavity_exchange),
        cavity_exchange_rate_kg_s=cavity_exchange_frames,
        cumulative_cavity_exchange_kg=total_cavity_exchange,
        cavity_pressure_history_pa=None if cavity_pressure_history is None else cavity_pressure_history.copy(),
        internal_steps=steps, rejected_transport_trials=rejected_transport_trials,
        grid_shape=config.shape,
        lengths_m=(config.length_x_m, config.length_y_m, config.length_z_m),
        sand_mask=sand_mask, config=config)


def simulate_moisture_grid_3d(
    boundary_times_s: Sequence[float],
    hot_face_temperatures_c: Sequence[float] | dict[str, np.ndarray],
    config: MoistureGrid3DConfig,
    cavity_vapour_pressure_pa: Sequence[float] | None = None,
    *,
    richards_config=None,
) -> MoistureGrid3DResult:
    """Run a structured-grid heat/water model with implicit heat and vapour transport.

    The domain, boundary inputs, instantaneous local phase equilibrium, and
    water/energy ledgers match the former research model. Backward-Euler heat
    and Darcy vapour diffusion remove explicit Fourier and donor-depletion
    stability restrictions. This is still a pure-water-vapour model: it does
    optionally advances mobile liquid with Richards transport before local
    phase equilibration. Dry-air and binder gas use the separate network.
    """
    config.validate()
    times = np.asarray(boundary_times_s, dtype=float)
    if times.ndim != 1 or times.size < 2 or np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Boundary times must be finite, strictly increasing, and contain at least two samples.")
    wall_names = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
    wall_index = {name: index for index, name in enumerate(wall_names)}
    spatial = isinstance(hot_face_temperatures_c, dict)
    cavity_mode = config.cavity_bounds_m is not None
    if spatial:
        if not cavity_mode or config.cavity_shape != "box" or set(hot_face_temperatures_c) != set(wall_names):
            raise ValueError("Spatial wall temperatures require a box cavity and exactly six named wall fields.")
        spatial_shapes = {
            "x_min": (times.size, config.cells_z, config.cells_y),
            "x_max": (times.size, config.cells_z, config.cells_y),
            "y_min": (times.size, config.cells_z, config.cells_x),
            "y_max": (times.size, config.cells_z, config.cells_x),
            "z_min": (times.size, config.cells_y, config.cells_x),
            "z_max": (times.size, config.cells_y, config.cells_x),
        }
        wall_fields = {name: np.asarray(hot_face_temperatures_c[name], dtype=float) for name in wall_names}
        for name, expected in spatial_shapes.items():
            if wall_fields[name].shape != expected or np.any(~np.isfinite(wall_fields[name])) or np.any(wall_fields[name] < 0):
                raise ValueError(f"Spatial cavity wall {name} needs non-negative finite temperatures with shape {expected}.")
        hot = None
    else:
        hot = np.asarray(hot_face_temperatures_c, dtype=float)
        wall_fields = None
        if np.any(~np.isfinite(hot)) or np.any(hot < 0):
            raise ValueError("Boundary temperatures must be finite and non-negative; ice is not modeled.")
    scalar = not spatial and hot.shape == times.shape
    six = not spatial and hot.shape == (times.size, 6)
    spatial_shape = (times.size, config.cells_z, config.cells_y)
    if not spatial and not scalar and not six and hot.shape != spatial_shape:
        raise ValueError(f"Temperature input must have shape {times.shape}, {(times.size, 6)}, or {spatial_shape}.")
    if (spatial or six) and not cavity_mode:
        raise ValueError("Wall-resolved boundary temperatures require cavity mode.")
    cavity_pressure = None
    if cavity_vapour_pressure_pa is not None:
        cavity_pressure = np.asarray(cavity_vapour_pressure_pa, dtype=float)
        if not cavity_mode or cavity_pressure.shape != times.shape or np.any(~np.isfinite(cavity_pressure)) or np.any(cavity_pressure < 0):
            raise ValueError("Cavity water-vapour pressure needs one finite non-negative Pa value per time sample and a defined cavity.")
    output_bytes = int(np.prod(config.shape) * times.size * 6 * 8)
    if output_bytes > 256 * 1024 * 1024:
        raise ValueError("Saved 3D fields exceed the 256 MiB memory limit; reduce grid cells or saved frames.")

    dx, dy, dz = config.spacing
    shape = config.shape
    nz, ny, nx = shape
    volume = dx * dy * dz
    property_table = np.asarray(config.sand_property_table, dtype=float) if config.sand_property_table else None
    if property_table is not None:
        cp_min = min(config.sand_cp_j_kgk, float(np.min(property_table[:, 1])))
        k_min = min(config.sand_k_w_mk, float(np.min(property_table[:, 2])))
        k_max = max(config.sand_k_w_mk, float(np.max(property_table[:, 2])))
    else:
        cp_min, k_min, k_max = config.sand_cp_j_kgk, config.sand_k_w_mk, config.sand_k_w_mk
    del cp_min, k_min
    ambient_k = config.ambient_temperature_c + 273.15
    ambient_pv = config.ambient_relative_humidity * float(_psat_if97_array(np.asarray(ambient_k)))

    if cavity_mode:
        x0, x1, y0, y1, z0, z1 = config.cavity_bounds_m
        xc, yc, zc = (np.arange(nx) + 0.5) * dx, (np.arange(ny) + 0.5) * dy, (np.arange(nz) + 0.5) * dz
        xg, yg, zg = xc[None, None, :], yc[None, :, None], zc[:, None, None]
        inside = ((xg >= x0) & (xg < x1) & (yg >= y0) & (yg < y1) & (zg >= z0) & (zg < z1))
        if config.cavity_shape == "box":
            cavity = inside
        elif config.cavity_shape == "sphere":
            center = ((x0+x1)/2, (y0+y1)/2, (z0+z1)/2)
            radius = (x1-x0)/2
            cavity = inside & ((xg-center[0])**2 + (yg-center[1])**2 + (zg-center[2])**2 <= radius**2)
        else:
            centers = ((x0+x1)/2, (y0+y1)/2, (z0+z1)/2)
            bounds = ((x0,x1),(y0,y1),(z0,z1))
            radial = [index for index, axis in enumerate("xyz") if axis != config.cavity_axis]
            coords = (xg, yg, zg)
            radius = (bounds[radial[0]][1]-bounds[radial[0]][0])/2
            distance2 = sum((coords[index]-centers[index])**2 for index in radial)
            cavity = inside & (distance2 <= radius**2)
        sand_mask = ~cavity
        if not np.any(cavity) or not np.any(sand_mask):
            raise ValueError("Cavity rasterization must contain both cavity and sand cells; adjust bounds or grid resolution.")
    else:
        sand_mask = np.ones(shape, dtype=bool)

    temperature = np.full(shape, config.initial_temperature_c, dtype=float)
    liquid = np.where(sand_mask, config.dry_bulk_density_kg_m3 * config.initial_moisture_kg_per_kg_dry_sand, 0.0)
    initial_vapour = config.porosity * ambient_pv / (R_WATER_VAPOUR * (config.initial_temperature_c + 273.15))
    vapour = np.where(sand_mask, initial_vapour, 0.0)
    initial_water = float(np.sum((liquid + vapour)[sand_mask]) * volume)
    initial_energy = float(np.sum((_sensible_energy_density(config, temperature) + config.latent_heat_j_kg * vapour)[sand_mask]) * volume)

    # Map the structured grid to a compact active-cell system and cache its
    # internal face topology. All fluxes use the same finite-volume faces.
    grid_id = np.arange(int(np.prod(shape)), dtype=np.int64).reshape(shape)
    active_flat = np.flatnonzero(sand_mask.ravel())
    compact = np.full(grid_id.size, -1, dtype=np.int64)
    compact[active_flat] = np.arange(active_flat.size)
    edge_i, edge_j, edge_flat_i, edge_flat_j = [], [], [], []
    edge_axis, edge_area, edge_spacing = [], [], []
    cavity_groups = []
    for axis, spacing, area, wall_low, wall_high in (
        (2, dx, dy*dz, "x_min", "x_max"),
        (1, dy, dx*dz, "y_min", "y_max"),
        (0, dz, dx*dy, "z_min", "z_max"),
    ):
        lo = [slice(None)] * 3; hi = [slice(None)] * 3
        lo[axis], hi[axis] = slice(None, -1), slice(1, None)
        lo, hi = tuple(lo), tuple(hi)
        both = sand_mask[lo] & sand_mask[hi]
        flat_lo, flat_hi = grid_id[lo][both], grid_id[hi][both]
        edge_flat_i.extend(flat_lo.tolist()); edge_flat_j.extend(flat_hi.tolist())
        edge_i.extend(compact[flat_lo].tolist()); edge_j.extend(compact[flat_hi].tolist())
        edge_axis.extend([axis] * len(flat_lo)); edge_area.extend([area] * len(flat_lo)); edge_spacing.extend([spacing] * len(flat_lo))
        if cavity_mode:
            low_sand = sand_mask[lo] & ~sand_mask[hi]
            high_sand = ~sand_mask[lo] & sand_mask[hi]
            for selection, face_name in ((low_sand, wall_high), (high_sand, wall_low)):
                flats = grid_id[lo][selection] if face_name == wall_high else grid_id[hi][selection]
                if flats.size:
                    cavity_groups.append((compact[flats], flats, axis, spacing, area, face_name))

    edge_i = np.asarray(edge_i, dtype=np.int64)
    edge_j = np.asarray(edge_j, dtype=np.int64)
    edge_flat_i = np.asarray(edge_flat_i, dtype=np.int64)
    edge_flat_j = np.asarray(edge_flat_j, dtype=np.int64)
    edge_axis = np.asarray(edge_axis, dtype=np.int8)
    edge_area = np.asarray(edge_area, dtype=float)
    edge_spacing = np.asarray(edge_spacing, dtype=float)
    active_temperature = temperature.ravel()[active_flat].copy()
    active_liquid = liquid.ravel()[active_flat].copy()
    active_vapour = vapour.ravel()[active_flat].copy()
    richards_transport = None
    richards_steps = 0
    if richards_config is not None:
        from .richards_transport import RichardsTransport
        richards_config.validate()
        if (richards_config.shape != config.shape
                or not np.allclose(richards_config.spacing_xyz_m, config.spacing)
                or not math.isclose(richards_config.porosity, config.porosity)):
            raise ValueError("Richards and heat grids must share dimensions and porosity.")
        if np.any(active_liquid / 1000.0 > config.porosity):
            raise ValueError("Initial liquid exceeds pore volume. Check moisture and dry bulk density.")
        ksat_xyz = np.asarray(richards_config.saturated_hydraulic_conductivity_xyz_m_s)
        richards_transport = RichardsTransport(
            richards_config, np.full(active_flat.size, volume), edge_i, edge_j,
            edge_area, edge_spacing, np.where(edge_axis == 0, edge_spacing, 0.0),
            ksat_xyz[2 - edge_axis],
        )
    rho = config.dry_bulk_density_kg_m3
    permeabilities = np.asarray((
        config.permeability_xyz_m2[0] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
        config.permeability_xyz_m2[1] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
        config.permeability_xyz_m2[2] if config.permeability_xyz_m2 is not None else config.intrinsic_permeability_m2,
    ), dtype=float)

    external_groups = []
    for face_name, axis, side, spacing, area in (
        ("x_min", 2, 0, dx, dy*dz), ("x_max", 2, -1, dx, dy*dz),
        ("y_min", 1, 0, dy, dx*dz), ("y_max", 1, -1, dy, dx*dz),
        ("z_min", 0, 0, dz, dx*dy), ("z_max", 0, -1, dz, dx*dy),
    ):
        selector = [slice(None)] * 3; selector[axis] = side; selector = tuple(selector)
        flats = grid_id[selector][sand_mask[selector]]
        if flats.size:
            external_groups.append((face_name, compact[flats], flats, axis, spacing, area))

    ambient_vapour = config.porosity * ambient_pv / (R_WATER_VAPOUR * ambient_k)
    frame_shape = (times.size,) + shape
    temp_frames = np.empty(frame_shape, dtype=float)
    liquid_frames = np.empty(frame_shape, dtype=float)
    vapour_frames = np.empty(frame_shape, dtype=float)
    pressure_frames = np.empty(frame_shape, dtype=float)
    evaporation_frames = np.zeros(frame_shape, dtype=float)
    condensation_frames = np.zeros(frame_shape, dtype=float)
    cavity_exchange_frames = np.zeros(times.size, dtype=float)
    temp_frames[0] = temperature; liquid_frames[0] = liquid; vapour_frames[0] = vapour
    pressure_frames[0] = vapour * R_WATER_VAPOUR * (temperature + 273.15) / config.porosity
    for field in (temp_frames, liquid_frames, vapour_frames, pressure_frames, evaporation_frames, condensation_frames):
        field[0, ~sand_mask] = np.nan

    def boundary_temperatures(seg, fraction):
        if spatial:
            return None
        return hot[seg] + fraction * (hot[seg + 1] - hot[seg])

    def wall_values(face_name, seg, fraction, flats, general_boundary):
        if spatial:
            field = wall_fields[face_name]
            z, y, x = np.unravel_index(flats, shape)
            if face_name.startswith("x_"):
                index = (z, y)
            elif face_name.startswith("y_"):
                index = (z, x)
            else:
                index = (y, x)
            return field[(seg, *index)] + fraction * (field[(seg + 1, *index)] - field[(seg, *index)])
        if scalar:
            return np.full(len(flats), float(general_boundary))
        if six:
            return np.full(len(flats), float(general_boundary[wall_index[face_name]]))
        z, y, _x = np.unravel_index(flats, shape)
        return general_boundary[z, y]

    total_vented = 0.0
    total_cavity_exchange = 0.0
    total_heat = 0.0
    steps = 0
    h_external = config.outside_heat_transfer_w_m2k

    for seg, segment_duration in enumerate(np.diff(times)):
        duration = float(segment_duration)
        evap_mass = np.zeros(active_flat.size, dtype=float)
        cond_mass = np.zeros(active_flat.size, dtype=float)
        cavity_mass_interval = 0.0
        elapsed = 0.0
        tolerance_time = max(1e-14, duration * 1e-13)
        while duration - elapsed > tolerance_time:
            if steps >= config.max_steps:
                raise ValueError(f"Run exceeds max_steps={config.max_steps:,}; increase the user timestep or reduce the saved interval count.")
            dt = min(config.max_time_step_s, duration - elapsed)
            frac = min(1.0, (elapsed + dt) / duration)
            general_boundary = boundary_temperatures(seg, frac)
            old_t = active_temperature.copy()
            old_h = _sensible_energy_density(config, old_t)
            guess_t = old_t.copy()

            # Build Robin boundaries: cavity/metal contact, imposed hot face,
            # and convective exterior. A nonlinear heat-capacity secant keeps
            # the backward-Euler residual consistent with Cp(T).
            boundary_indices = []
            boundary_g = []
            boundary_t = []
            for comp, flats, axis, spacing, area, face_name in cavity_groups:
                vals = wall_values(face_name, seg, frac, flats, general_boundary)
                boundary_indices.extend(comp.tolist())
                boundary_t.extend(np.asarray(vals, dtype=float).tolist())
                boundary_g.extend([0.0] * len(comp))
            hot_group = None
            if not cavity_mode:
                selector = grid_id[:, :, 0]
                flats = selector[sand_mask[:, :, 0]]
                comp = compact[flats]
                hot_values = (np.full(len(flats), float(general_boundary)) if scalar else
                              np.asarray(general_boundary, dtype=float)[np.unravel_index(flats, shape)[0],
                                                                        np.unravel_index(flats, shape)[1]])
                hot_group = (comp, flats, hot_values)
                boundary_indices.extend(comp.tolist())
                boundary_t.extend(np.asarray(hot_values, dtype=float).tolist())
                boundary_g.extend([0.0] * len(comp))
            for face_name, comp, flats, axis, spacing, area in external_groups:
                if not cavity_mode and face_name == "x_min":
                    continue
                boundary_indices.extend(comp.tolist())
                boundary_g.extend([h_external * area] * len(comp))
                boundary_t.extend([config.ambient_temperature_c] * len(comp))

            boundary_indices_array = np.asarray(boundary_indices, dtype=np.int64)
            boundary_t_array = np.asarray(boundary_t, dtype=float)
            boundary_g_array = np.asarray(boundary_g, dtype=float)
            converged_heat = False
            for _picard in range(30):
                cp_guess, k_guess = _sand_cp_k(config, guess_t)
                delta = guess_t - old_t
                h_guess = _sensible_energy_density(config, guess_t)
                use_secant = np.abs(delta) > 1e-8
                secant = np.empty_like(delta)
                np.divide(h_guess - old_h, delta, out=secant, where=use_secant)
                secant[~use_secant] = rho * cp_guess[~use_secant]
                storage = np.maximum(secant, 1e-12) * volume
                kflat = np.zeros(grid_id.size, dtype=float)
                kflat[active_flat] = k_guess
                k_i, k_j = kflat[edge_flat_i], kflat[edge_flat_j]
                k_face = 2.0 * k_i * k_j / np.maximum(k_i + k_j, 1e-300)
                edge_g = k_face * edge_area / edge_spacing
                # Replace contact-boundary placeholders using the matching
                # half-cell resistance. Exterior convection is in series with
                # conduction through the outer half-cell as well.
                cursor = 0
                for comp, flats, axis, spacing, area, face_name in cavity_groups:
                    local_k = kflat[flats]
                    count = len(comp)
                    boundary_g_array[cursor:cursor+count] = area / (1.0 / config.hot_face_contact_w_m2k + spacing / (2.0 * local_k))
                    cursor += count
                if hot_group is not None:
                    comp, flats, _vals = hot_group
                    local_k = kflat[flats]
                    count = len(comp)
                    boundary_g_array[cursor:cursor+count] = (dy * dz) / (1.0 / config.hot_face_contact_w_m2k + dx / (2.0 * local_k))
                    cursor += count
                for face_name, comp, flats, axis, spacing, area in external_groups:
                    if not cavity_mode and face_name == "x_min":
                        continue
                    local_k = kflat[flats]
                    count = len(comp)
                    boundary_g_array[cursor:cursor+count] = area / (1.0 / h_external + spacing / (2.0 * local_k))
                    cursor += count
                solution = solve_backward_euler_diffusion(
                    old_t, storage, edge_i, edge_j, edge_g,
                    boundary_indices_array, boundary_g_array, boundary_t_array, dt,
                    relative_tolerance=1e-9,
                )
                if np.min(solution) < 0:
                    raise ArithmeticError("Implicit heat solve produced a temperature below 0 °C; freezing is not represented.")
                if float(np.max(np.abs(solution - guess_t))) <= 1e-6:
                    guess_t = solution
                    converged_heat = True
                    break
                guess_t = 0.5 * guess_t + 0.5 * solution
            if not converged_heat:
                raise ArithmeticError("3D implicit heat/property iteration failed to converge; reduce the maximum time step or check material tables.")
            active_temperature = guess_t
            temperature.ravel()[active_flat] = active_temperature
            # Boundary energy integrated with the converged state.
            total_heat += float(np.sum(boundary_g_array * (boundary_t_array - active_temperature[boundary_indices_array])) * dt)

            p_cavity = 0.0
            if cavity_pressure is not None:
                p_cavity = float(cavity_pressure[seg] + frac * (cavity_pressure[seg + 1] - cavity_pressure[seg]))
            old_v = active_vapour.copy()
            guess_v = old_v.copy()
            converged_v = False
            vent_groups = []
            cavity_gas_groups = []
            # Pressure boundaries are paired with the sand half-cell; cavity
            # walls remain closed when no pressure history is supplied.
            for face_name, comp, flats, axis, spacing, area in external_groups:
                if face_name not in config.open_vapour_faces:
                    continue
                vent_groups.append((comp, flats, axis, spacing, area, face_name))
            if cavity_pressure is not None:
                cavity_gas_groups = [(comp, flats, axis, spacing, area, face)
                                     for comp, flats, axis, spacing, area, face in cavity_groups]

            for _picard in range(40):
                full_v = np.zeros(grid_id.size, dtype=float)
                full_v[active_flat] = guess_v
                full_t = temperature.ravel()
                v_i, v_j = full_v[edge_flat_i], full_v[edge_flat_j]
                t_i, t_j = full_t[edge_flat_i] + 273.15, full_t[edge_flat_j] + 273.15
                rho_face = np.maximum(0.5 * (v_i + v_j) / config.porosity, 0.0)
                temp_face = 0.5 * (t_i + t_j)
                # The ndarray is ordered z,y,x while permeability is stored
                # in the user-facing x,y,z convention.
                permeability_by_array_axis = permeabilities[[2, 1, 0]]
                edge_g_v = (permeability_by_array_axis[edge_axis] / config.vapour_viscosity_pa_s
                            * rho_face * R_WATER_VAPOUR * temp_face / config.porosity
                            / edge_spacing * edge_area)
                gas_bi, gas_bg, gas_bv, gas_kind = [], [], [], []
                for comp, flats, axis, spacing, area, face_name in vent_groups:
                    cell_t = full_t[flats] + 273.15
                    vb = np.full(len(comp), ambient_vapour)
                    pore_density = 0.5 * (full_v[flats] / config.porosity + vb / config.porosity)
                    conductance = (permeabilities[2 - axis] / config.vapour_viscosity_pa_s
                                   * pore_density * R_WATER_VAPOUR * 0.5 * (cell_t + ambient_k)
                                   / config.porosity / (0.5 * spacing) * area)
                    gas_bi.extend(comp.tolist()); gas_bg.extend(conductance.tolist()); gas_bv.extend(vb.tolist()); gas_kind.extend(["vent"] * len(comp))
                for comp, flats, axis, spacing, area, face_name in cavity_gas_groups:
                    cell_t = full_t[flats] + 273.15
                    vb = config.porosity * p_cavity / (R_WATER_VAPOUR * cell_t)
                    pore_density = 0.5 * (full_v[flats] / config.porosity + vb / config.porosity)
                    conductance = (permeabilities[2 - axis] / config.vapour_viscosity_pa_s
                                   * pore_density * R_WATER_VAPOUR * cell_t / config.porosity
                                   / (0.5 * spacing) * area)
                    gas_bi.extend(comp.tolist()); gas_bg.extend(conductance.tolist()); gas_bv.extend(vb.tolist()); gas_kind.extend(["cavity"] * len(comp))
                gas_bi = np.asarray(gas_bi, dtype=np.int64)
                gas_bg = np.maximum(np.asarray(gas_bg, dtype=float), 0.0)
                gas_bv = np.asarray(gas_bv, dtype=float)
                solution_v = solve_backward_euler_diffusion(
                    old_v, np.full_like(old_v, volume), edge_i, edge_j, edge_g_v,
                    gas_bi, gas_bg, gas_bv, dt, relative_tolerance=1e-9,
                )
                if np.min(solution_v) < -1e-12:
                    raise ArithmeticError("Implicit Darcy solve produced negative water-vapour concentration.")
                solution_v = np.maximum(solution_v, 0.0)
                rel = float(np.max(np.abs(solution_v - guess_v) / np.maximum(1e-12, np.maximum(np.abs(solution_v), np.abs(guess_v)))))
                if rel <= 1e-7:
                    guess_v = solution_v
                    converged_v = True
                    final_gas_bi, final_gas_bg, final_gas_bv, final_gas_kind = gas_bi, gas_bg, gas_bv, gas_kind
                    break
                guess_v = 0.5 * guess_v + 0.5 * solution_v
            if not converged_v:
                raise ArithmeticError("3D implicit Darcy/property iteration failed to converge; reduce the maximum time step or review permeability.")

            active_vapour = guess_v
            gas_out = final_gas_bg * (active_vapour[final_gas_bi] - final_gas_bv)
            vent_rate = float(sum(value for value, kind in zip(gas_out, final_gas_kind) if kind == "vent"))
            cavity_rate = float(sum(value for value, kind in zip(gas_out, final_gas_kind) if kind == "cavity"))
            total_vented += vent_rate * dt
            cavity_mass_interval += cavity_rate * dt
            if richards_transport is not None:
                theta, liquid_steps = richards_transport.advance(active_liquid / 1000.0, dt)
                active_liquid = theta * 1000.0
                richards_steps += liquid_steps
                if richards_steps > richards_config.max_internal_steps:
                    raise ValueError("Coupled Richards transport exceeded its internal-step limit.")
            previous_liquid = active_liquid.copy()
            active_temperature, active_liquid, active_vapour = _equilibrate_fields(
                active_temperature, active_liquid, active_vapour, config)
            if richards_transport is not None and np.any(active_liquid / 1000.0 > config.porosity + 1e-8):
                raise ArithmeticError("Condensation exceeded pore volume in the coupled liquid model.")
            delta_liquid = active_liquid - previous_liquid
            evap_mass += np.maximum(-delta_liquid, 0.0) * volume
            cond_mass += np.maximum(delta_liquid, 0.0) * volume
            temperature.ravel()[active_flat] = active_temperature
            liquid.ravel()[active_flat] = active_liquid
            vapour.ravel()[active_flat] = active_vapour
            steps += 1
            elapsed += dt

        frame = seg + 1
        temp_frames[frame] = temperature
        liquid_frames[frame] = liquid
        vapour_frames[frame] = vapour
        pressure_frames[frame] = vapour * R_WATER_VAPOUR * (temperature + 273.15) / config.porosity
        # The accumulators are kg per active cell; result fields are kg/m³/s
        # and regional integration multiplies them by cell volume.
        evaporation_frames[frame].ravel()[active_flat] = evap_mass / (volume * duration)
        condensation_frames[frame].ravel()[active_flat] = cond_mass / (volume * duration)
        cavity_exchange_frames[frame] = cavity_mass_interval / duration
        total_cavity_exchange += cavity_mass_interval
        for field in (temp_frames, liquid_frames, vapour_frames, pressure_frames,
                      evaporation_frames, condensation_frames):
            field[frame, ~sand_mask] = np.nan

    final_water = float(np.sum((liquid + vapour)[sand_mask]) * volume)
    final_energy = float(np.sum((_sensible_energy_density(config, temperature) + config.latent_heat_j_kg * vapour)[sand_mask]) * volume)
    vented_energy = config.latent_heat_j_kg * (total_vented + total_cavity_exchange)
    return MoistureGrid3DResult(
        times_s=times.copy(), temperature_c=temp_frames, liquid_water_kg_m3=liquid_frames,
        vapour_water_kg_m3=vapour_frames, vapour_partial_pressure_pa=pressure_frames,
        evaporation_kg_m3_s=evaporation_frames, condensation_kg_m3_s=condensation_frames,
        cumulative_vented_kg=total_vented, cavity_exchange_rate_kg_s=cavity_exchange_frames,
        cumulative_cavity_exchange_kg=total_cavity_exchange,
        cavity_pressure_history_pa=None if cavity_pressure is None else cavity_pressure.copy(),
        initial_water_kg=initial_water, final_water_kg=final_water,
        water_balance_error_kg=final_water + total_vented + total_cavity_exchange - initial_water,
        initial_energy_j=initial_energy, final_energy_j=final_energy,
        net_boundary_heat_j=total_heat, vented_latent_energy_j=vented_energy,
        energy_balance_error_j=final_energy - initial_energy - total_heat + vented_energy,
        internal_steps=steps, rejected_transport_trials=0, grid_shape=shape,
        lengths_m=(config.length_x_m, config.length_y_m, config.length_z_m),
        sand_mask=sand_mask, config=config,
        richards_coupled=richards_transport is not None, richards_internal_steps=richards_steps,
    )
