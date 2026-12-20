"""Conservative 1D Richards flow for mobile liquid in moulding sand.

This is an isothermal liquid-flow component. It is deliberately separate from
the heat/steam model until retention and conductivity curves have been measured
for the actual compacted sand recipe. No green-sand parameters are guessed.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import diags, lil_matrix


@dataclass(frozen=True)
class RichardsColumnConfig:
    length_m: float
    cells: int
    porosity: float
    residual_water_content: float
    van_genuchten_alpha_per_m: float
    van_genuchten_n: float
    saturated_hydraulic_conductivity_m_s: float
    mualem_l: float = 0.5
    max_time_step_s: float = 1.0
    max_internal_steps: int = 2_000_000

    def validate(self) -> None:
        vals = (self.length_m, self.porosity, self.van_genuchten_alpha_per_m,
                self.van_genuchten_n, self.saturated_hydraulic_conductivity_m_s,
                self.max_time_step_s)
        if any(not math.isfinite(v) or v <= 0 for v in vals):
            raise ValueError("Length, porosity, VG alpha/n, saturated conductivity, and timestep must be finite and positive.")
        if not isinstance(self.cells, int) or not 2 <= self.cells <= 20000:
            raise ValueError("Richards column cell count must be an integer from 2 to 20,000.")
        if not 0 < self.residual_water_content < self.porosity < 1:
            raise ValueError("Water contents must satisfy 0 < residual < porosity < 1.")
        if self.van_genuchten_n <= 1:
            raise ValueError("van Genuchten n must exceed 1.")
        if not math.isfinite(self.mualem_l) or not 0 <= self.mualem_l <= 2:
            raise ValueError("Mualem l must be finite and between 0 and 2.")
        if not isinstance(self.max_internal_steps, int) or self.max_internal_steps < 1:
            raise ValueError("Maximum internal steps must be a positive integer.")


@dataclass(frozen=True)
class RichardsColumnResult:
    times_s: np.ndarray
    volumetric_water_content: np.ndarray
    pressure_head_m: np.ndarray
    outflow_rate_m_s: np.ndarray
    cumulative_outflow_m: np.ndarray
    water_balance_error_m: np.ndarray
    internal_steps: int
    config: RichardsColumnConfig


def _head_from_content(theta: np.ndarray, config: RichardsColumnConfig) -> np.ndarray:
    theta_r, theta_s = config.residual_water_content, config.porosity
    effective = np.clip((theta - theta_r) / (theta_s - theta_r), 1e-10, 1.0)
    m = 1.0 - 1.0 / config.van_genuchten_n
    head = -np.power(np.power(effective, -1.0 / m) - 1.0, 1.0 / config.van_genuchten_n)
    head /= config.van_genuchten_alpha_per_m
    return np.where(effective >= 1.0, 0.0, head)


def _content_from_head(head_m: np.ndarray, config: RichardsColumnConfig) -> np.ndarray:
    suction = np.maximum(0.0, -np.asarray(head_m, dtype=float))
    m = 1.0 - 1.0 / config.van_genuchten_n
    effective = np.power(1.0 + np.power(config.van_genuchten_alpha_per_m * suction,
                                        config.van_genuchten_n), -m)
    return config.residual_water_content + (config.porosity - config.residual_water_content) * effective


def _hydraulic_conductivity(theta: np.ndarray, config: RichardsColumnConfig) -> np.ndarray:
    effective = np.clip((theta - config.residual_water_content)
                        / (config.porosity - config.residual_water_content), 1e-10, 1.0)
    m = 1.0 - 1.0 / config.van_genuchten_n
    inner = np.maximum(0.0, 1.0 - np.power(1.0 - np.power(effective, 1.0 / m), m))
    relative = np.power(effective, config.mualem_l) * inner * inner
    return config.saturated_hydraulic_conductivity_m_s * relative


def simulate_richards_column(
    times_s: Sequence[float],
    initial_volumetric_water_content: Sequence[float],
    config: RichardsColumnConfig,
    *,
    bottom_pressure_head_m: Sequence[float] | None = None,
    top_pressure_head_m: Sequence[float] | None = None,
) -> RichardsColumnResult:
    """Simulate isothermal 1D mobile-liquid flow with mixed-form Richards FV.

    The column coordinate is positive upward. Internal and boundary fluxes use
    Darcy-Buckingham flow, `q = -K(theta) * grad(h + z)`. Boundary pressure
    heads are prescribed at the end faces; omit either history for a no-flow
    boundary. Positive cumulative outflow is water leaving either boundary.
    Inputs/outputs use SI water volume per bulk volume, equivalent water depth
    in metres for column inventory/outflow, and seconds. Multiply depth by
    liquid-water density to report mass per unit area.
    """
    config.validate()
    times = np.asarray(times_s, dtype=float)
    theta0 = np.asarray(initial_volumetric_water_content, dtype=float)
    if times.ndim != 1 or times.size < 2 or np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Times must be finite, strictly increasing, and contain at least two samples.")
    if theta0.shape != (config.cells,) or np.any(~np.isfinite(theta0)):
        raise ValueError(f"Initial water content must contain {config.cells} finite cell values.")
    if np.any(theta0 < config.residual_water_content) or np.any(theta0 > config.porosity):
        raise ValueError("Initial water content must be between residual content and porosity; saturated excess/ponding is unsupported.")

    def boundary_history(values, label):
        if values is None:
            return None
        arr = np.asarray(values, dtype=float)
        if arr.shape != times.shape or np.any(~np.isfinite(arr)) or np.any(arr > 0):
            raise ValueError(f"{label} must have one finite non-positive pressure head in metres per time sample.")
        return arr

    bottom = boundary_history(bottom_pressure_head_m, "Bottom pressure-head history")
    top = boundary_history(top_pressure_head_m, "Top pressure-head history")
    dx = config.length_m / config.cells
    pore_floor = config.residual_water_content
    theta_frames = np.empty((times.size, config.cells), dtype=float)
    head_frames = np.empty_like(theta_frames)
    outflow_rate_frames = np.zeros(times.size, dtype=float)
    cumulative_outflow_frames = np.zeros(times.size, dtype=float)
    balance_frames = np.zeros(times.size, dtype=float)
    theta_frames[0] = theta0
    head_frames[0] = _head_from_content(theta0, config)
    initial_inventory_m = float(np.sum(theta0) * dx)
    cumulative_outflow = 0.0
    internal_steps_total = 0
    base_sparsity = diags((np.ones(config.cells - 1), np.ones(config.cells),
                           np.ones(config.cells - 1)), (-1, 0, 1), format="lil")
    sparsity = lil_matrix((config.cells + 1, config.cells + 1), dtype=np.int8)
    sparsity[:config.cells, :config.cells] = base_sparsity
    sparsity[config.cells, 0] = 1
    sparsity[config.cells, config.cells - 1] = 1

    def interpolated(history, t, t0, t1):
        if history is None:
            return None
        frac = min(1.0, max(0.0, (t - t0) / (t1 - t0)))
        return float(history[segment] + frac * (history[segment + 1] - history[segment]))

    for segment, duration in enumerate(np.diff(times)):
        t0, t1 = float(times[segment]), float(times[segment + 1])
        old = theta_frames[segment].copy()

        def fluxes(theta, t):
            theta_eval = np.clip(theta, pore_floor, config.porosity)
            heads = _head_from_content(theta_eval, config)
            conductivity = _hydraulic_conductivity(theta_eval, config)
            interior_k = 2.0 * conductivity[:-1] * conductivity[1:] / np.maximum(
                conductivity[:-1] + conductivity[1:], 1e-300)
            q = np.zeros(config.cells + 1, dtype=float)
            q[1:-1] = -interior_k * (np.diff(heads) / dx + 1.0)
            hb = interpolated(bottom, t, t0, t1)
            if hb is not None:
                kb = config.saturated_hydraulic_conductivity_m_s
                face_k = 2.0 * conductivity[0] * kb / max(conductivity[0] + kb, 1e-300)
                q[0] = -face_k * ((heads[0] - hb) / (0.5 * dx) + 1.0)
            ht = interpolated(top, t, t0, t1)
            if ht is not None:
                kt = config.saturated_hydraulic_conductivity_m_s
                face_k = 2.0 * conductivity[-1] * kt / max(conductivity[-1] + kt, 1e-300)
                q[-1] = -face_k * ((ht - heads[-1]) / (0.5 * dx) + 1.0)
            return q

        def rhs(t, theta):
            q = fluxes(theta[:config.cells], t)
            dtheta = -(q[1:] - q[:-1]) / dx
            return np.concatenate((dtheta, [q[-1] - q[0]]))

        sol = solve_ivp(
            rhs, (t0, t1), np.concatenate((old, [cumulative_outflow])), method="BDF",
            max_step=min(config.max_time_step_s, float(duration)),
            rtol=2e-7, atol=1e-10, jac_sparsity=sparsity.tocsc(),
        )
        if not sol.success:
            raise ArithmeticError(f"Richards solve failed in interval {segment}: {sol.message}")
        internal_steps_total += max(0, len(sol.t) - 1)
        if internal_steps_total > config.max_internal_steps:
            raise ValueError(f"Richards solve exceeded {config.max_internal_steps:,} internal steps; increase max timestep or shorten the history.")
        new = sol.y[:config.cells, -1]
        cumulative_outflow = float(sol.y[config.cells, -1])
        if np.any(new < pore_floor - 1e-7) or np.any(new > config.porosity + 1e-7):
            raise ArithmeticError("Richards solution left the unsaturated water-content range; provide boundary/retention data that avoid unsupported ponding or dry-out.")
        new = np.clip(new, pore_floor, config.porosity)
        theta_frames[segment + 1] = new
        head_frames[segment + 1] = _head_from_content(new, config)
        outflow_rate_frames[segment + 1] = (cumulative_outflow - cumulative_outflow_frames[segment]) / float(duration)
        cumulative_outflow_frames[segment + 1] = cumulative_outflow
        balance_frames[segment + 1] = float(np.sum(new) * dx + cumulative_outflow - initial_inventory_m)

    return RichardsColumnResult(times, theta_frames, head_frames, outflow_rate_frames,
                                cumulative_outflow_frames, balance_frames,
                                internal_steps_total, config)
