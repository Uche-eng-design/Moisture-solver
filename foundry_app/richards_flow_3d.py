"""Conservative 3D isothermal Richards flow on a structured sand grid.

This component resolves lateral and vertical mobile-liquid redistribution. It
is intentionally independent of the thermal/vapour and gas-network solvers:
the van Genuchten/Mualem retention and conductivity parameters must be measured
for the actual compacted recipe before they can be used for predictions.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import lil_matrix


@dataclass(frozen=True)
class RichardsGrid3DConfig:
    length_x_m: float
    length_y_m: float
    length_z_m: float
    cells_x: int
    cells_y: int
    cells_z: int
    porosity: float
    residual_water_content: float
    van_genuchten_alpha_per_m: float
    van_genuchten_n: float
    saturated_hydraulic_conductivity_xyz_m_s: tuple[float, float, float]
    mualem_l: float = 0.5
    max_time_step_s: float = 1.0
    max_internal_steps: int = 2_000_000

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.cells_z, self.cells_y, self.cells_x

    @property
    def spacing_xyz_m(self) -> tuple[float, float, float]:
        return (self.length_x_m / self.cells_x,
                self.length_y_m / self.cells_y,
                self.length_z_m / self.cells_z)

    def validate(self) -> None:
        positive = (self.length_x_m, self.length_y_m, self.length_z_m,
                    self.van_genuchten_alpha_per_m, self.van_genuchten_n,
                    self.max_time_step_s, *self.saturated_hydraulic_conductivity_xyz_m_s)
        if any(not math.isfinite(value) or value <= 0 for value in positive):
            raise ValueError("Lengths, van Genuchten parameters, timestep, and directional saturated conductivities must be positive and finite.")
        if len(self.saturated_hydraulic_conductivity_xyz_m_s) != 3:
            raise ValueError("Provide Ksat in X, Y, Z order.")
        if any(not isinstance(value, int) or value < 2 or value > 80
               for value in (self.cells_x, self.cells_y, self.cells_z)):
            raise ValueError("Each grid dimension must be an integer from 2 to 80.")
        if self.cells_x * self.cells_y * self.cells_z > 20_000:
            raise ValueError("The research solver is limited to 20,000 grid cells per run.")
        if not 0 < self.residual_water_content < self.porosity < 1:
            raise ValueError("Water contents must satisfy 0 < residual < porosity < 1.")
        if self.van_genuchten_n <= 1:
            raise ValueError("van Genuchten n must exceed 1.")
        if not math.isfinite(self.mualem_l) or not 0 <= self.mualem_l <= 2:
            raise ValueError("Mualem l must be finite and between 0 and 2.")
        if not isinstance(self.max_internal_steps, int) or self.max_internal_steps < 1:
            raise ValueError("Maximum internal steps must be a positive integer.")


@dataclass(frozen=True)
class RichardsGrid3DResult:
    times_s: np.ndarray
    volumetric_water_content: np.ndarray  # time,z,y,x; NaN outside sand mask
    pressure_head_m: np.ndarray  # time,z,y,x; NaN outside sand mask
    water_inventory_m3: np.ndarray
    water_balance_error_m3: np.ndarray
    internal_steps: int
    sand_mask: np.ndarray
    config: RichardsGrid3DConfig


def _effective_saturation(theta: np.ndarray, config: RichardsGrid3DConfig) -> np.ndarray:
    return np.clip((theta - config.residual_water_content)
                   / (config.porosity - config.residual_water_content), 1e-10, 1.0)


def _head_from_content(theta: np.ndarray, config: RichardsGrid3DConfig) -> np.ndarray:
    effective = _effective_saturation(theta, config)
    m = 1.0 - 1.0 / config.van_genuchten_n
    head = -np.power(np.power(effective, -1.0 / m) - 1.0,
                     1.0 / config.van_genuchten_n) / config.van_genuchten_alpha_per_m
    return np.where(effective >= 1.0, 0.0, head)


def _conductivity(theta: np.ndarray, ksat: np.ndarray,
                  config: RichardsGrid3DConfig) -> np.ndarray:
    effective = _effective_saturation(theta, config)
    m = 1.0 - 1.0 / config.van_genuchten_n
    inner = np.maximum(0.0, 1.0 - np.power(1.0 - np.power(effective, 1.0 / m), m))
    relative = np.power(effective, config.mualem_l) * inner * inner
    return ksat * relative


def simulate_richards_grid_3d(
    times_s: Sequence[float],
    initial_volumetric_water_content: np.ndarray,
    config: RichardsGrid3DConfig,
    *,
    sand_mask: np.ndarray | None = None,
    relative_tolerance: float = 2e-7,
) -> RichardsGrid3DResult:
    """Solve isothermal 3D mobile-water flow with closed/no-flow boundaries.

    Uses the mixed-form Richards equation in volumetric water content,
    ``d(theta)/dt + div(q) = 0``, with ``q = -K(theta) grad(h + z)``.
    Coordinates are X/Y horizontal and Z positive upward. Internal voxel faces
    use harmonic means of the Mualem conductivity. All external faces are
    impermeable; the sand mask may describe a mould region/cavity exclusion.
    It does not model evaporation, condensation, bound water, temperature
    effects, or gas pressure.
    """
    config.validate()
    times = np.asarray(times_s, dtype=float)
    if times.ndim != 1 or times.size < 2 or np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Times must be finite, strictly increasing, and contain at least two samples.")
    if not math.isfinite(relative_tolerance) or relative_tolerance <= 0:
        raise ValueError("Relative tolerance must be positive and finite.")
    theta_grid = np.asarray(initial_volumetric_water_content, dtype=float)
    if theta_grid.shape != config.shape or np.any(~np.isfinite(theta_grid)):
        raise ValueError(f"Initial water content must be a finite array of shape {config.shape} (z,y,x).")
    mask = np.ones(config.shape, dtype=bool) if sand_mask is None else np.asarray(sand_mask, dtype=bool)
    if mask.shape != config.shape or not np.any(mask):
        raise ValueError(f"Sand mask must be non-empty and have shape {config.shape} (z,y,x).")
    theta0 = theta_grid[mask]
    if np.any(theta0 < config.residual_water_content) or np.any(theta0 > config.porosity):
        raise ValueError("Initial water content in sand cells must lie between residual content and porosity.")

    flat_mask = mask.ravel()
    flat_grid_ids = np.arange(mask.size, dtype=np.int64).reshape(config.shape)
    active_flat = np.flatnonzero(flat_mask)
    compact = np.full(mask.size, -1, dtype=np.int64)
    compact[active_flat] = np.arange(active_flat.size)
    edge_i_parts, edge_j_parts, edge_axis_parts = [], [], []
    for array_axis, material_axis in ((2, 0), (1, 1), (0, 2)):
        low = [slice(None)] * 3
        high = [slice(None)] * 3
        low[array_axis] = slice(None, -1)
        high[array_axis] = slice(1, None)
        pair_mask = mask[tuple(low)] & mask[tuple(high)]
        if np.any(pair_mask):
            low_flat = flat_grid_ids[tuple(low)][pair_mask]
            high_flat = flat_grid_ids[tuple(high)][pair_mask]
            edge_i_parts.append(compact[low_flat])
            edge_j_parts.append(compact[high_flat])
            edge_axis_parts.append(np.full(len(low_flat), material_axis, dtype=np.int8))
    if edge_i_parts:
        edge_i = np.concatenate(edge_i_parts)
        edge_j = np.concatenate(edge_j_parts)
        edge_axis = np.concatenate(edge_axis_parts)
    else:
        edge_i = np.empty(0, dtype=np.int64)
        edge_j = np.empty(0, dtype=np.int64)
        edge_axis = np.empty(0, dtype=np.int8)
    dx, dy, dz = config.spacing_xyz_m
    spacing_xyz = np.asarray((dx, dy, dz), dtype=float)
    edge_spacing = spacing_xyz[edge_axis]
    gravity_gradient = (edge_axis == 2).astype(float)
    ksat_xyz = np.asarray(config.saturated_hydraulic_conductivity_xyz_m_s, dtype=float)
    ksat_edge = ksat_xyz[edge_axis]

    n = len(active_flat)
    sparsity = lil_matrix((n, n), dtype=np.int8)
    for cell in range(n):
        sparsity[cell, cell] = 1
    for i, j in zip(edge_i, edge_j):
        sparsity[i, j] = 1
        sparsity[j, i] = 1
    jac_sparsity = sparsity.tocsc()

    theta_frames = np.full((times.size,) + config.shape, np.nan, dtype=float)
    head_frames = np.full_like(theta_frames, np.nan)
    theta_frames[0, mask] = theta0
    head_frames[0, mask] = _head_from_content(theta0, config)
    cell_volume = dx * dy * dz
    initial_inventory = float(np.sum(theta0) * cell_volume)
    inventory = np.zeros(times.size, dtype=float)
    balance = np.zeros(times.size, dtype=float)
    inventory[0] = initial_inventory
    total_steps = 0

    def rhs(_time: float, theta_state: np.ndarray) -> np.ndarray:
        theta_eval = np.clip(theta_state, config.residual_water_content, config.porosity)
        heads = _head_from_content(theta_eval, config)
        dtheta = np.zeros_like(theta_state)
        if edge_i.size:
            relative_conductivity = _conductivity(theta_eval, np.ones_like(theta_eval), config)
            k_i = relative_conductivity[edge_i] * ksat_edge
            k_j = relative_conductivity[edge_j] * ksat_edge
            harmonic = 2.0 * k_i * k_j / np.maximum(k_i + k_j, 1e-300)
            flux = -harmonic * ((heads[edge_j] - heads[edge_i]) / edge_spacing
                                + gravity_gradient)
            divergence = flux / edge_spacing
            np.add.at(dtheta, edge_i, -divergence)
            np.add.at(dtheta, edge_j, divergence)
        return dtheta

    theta = theta0.copy()
    for interval, duration in enumerate(np.diff(times)):
        solution = solve_ivp(
            rhs, (float(times[interval]), float(times[interval + 1])), theta,
            method="BDF", max_step=min(config.max_time_step_s, float(duration)),
            rtol=relative_tolerance, atol=1e-10, jac_sparsity=jac_sparsity,
        )
        if not solution.success:
            raise ArithmeticError(f"3D Richards solve failed in interval {interval}: {solution.message}")
        total_steps += max(0, len(solution.t) - 1)
        if total_steps > config.max_internal_steps:
            raise ValueError(f"3D Richards solve exceeded {config.max_internal_steps:,} internal steps; increase the maximum timestep or shorten the history.")
        theta = solution.y[:, -1]
        if np.any(theta < config.residual_water_content - 1e-7) or np.any(theta > config.porosity + 1e-7):
            raise ArithmeticError("3D Richards state left the physical saturation range; reduce the timestep or review the retention parameters.")
        theta = np.clip(theta, config.residual_water_content, config.porosity)
        frame = interval + 1
        theta_frames[frame, mask] = theta
        head_frames[frame, mask] = _head_from_content(theta, config)
        inventory[frame] = float(np.sum(theta) * cell_volume)
        balance[frame] = inventory[frame] - initial_inventory

    return RichardsGrid3DResult(times, theta_frames, head_frames, inventory,
                                balance, total_steps, mask.copy(), config)
