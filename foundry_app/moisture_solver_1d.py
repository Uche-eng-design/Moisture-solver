"""Research-grade 1D green-sand heat / water-vapour column prototype.

This model is intentionally a one-dimensional slab. It solves transient
conduction in the sand, local liquid/vapour phase equilibrium with latent
energy, and pressure-driven water-vapour transport using an ideal-steam Darcy
approximation. Optional tabulated Cp/k(T) changes sensible enthalpy and
conductive face fluxes. It omits dry air, capillary and bound water,
non-equilibrium kinetics, and 3D geometry. It is not a validated foundry
prediction tool.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np


R_WATER_VAPOUR = 461.526  # J/(kg K)
P_REF_MPA = 1.0


def saturation_pressure_if97_pa(temperature_k: float) -> float:
    """IAPWS-IF97 Region 4 saturation pressure (0 °C to critical point)."""
    if not math.isfinite(temperature_k) or not 273.15 <= temperature_k <= 647.096:
        raise ValueError("IF97 saturation pressure is valid here only from 273.15 K to 647.096 K.")
    n1, n2 = 0.11670521452767e4, -0.72421316703206e6
    n3, n4, n5 = -0.17073846940092e2, 0.12020824702470e5, -0.32325550322333e7
    n6, n7, n8 = 0.14915108613530e2, -0.48232657361591e4, 0.40511340542057e6
    n9, n10 = -0.23855557567849, 0.65017534844798e3
    theta = temperature_k + n9 / (temperature_k - n10)
    a = theta * theta + n1 * theta + n2
    b = n3 * theta * theta + n4 * theta + n5
    c = n6 * theta * theta + n7 * theta + n8
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0 or c <= 0:
        raise ArithmeticError("Could not evaluate IF97 saturation pressure at this temperature.")
    return P_REF_MPA * 1e6 * (2.0 * c / (-b + math.sqrt(discriminant))) ** 4


@dataclass(frozen=True)
class MoistureColumnConfig:
    thickness_m: float
    cell_count: int
    dry_bulk_density_kg_m3: float
    sand_cp_j_kgk: float
    sand_k_w_mk: float
    porosity: float
    intrinsic_permeability_m2: float
    initial_moisture_kg_per_kg_dry_sand: float
    initial_temperature_c: float
    ambient_temperature_c: float
    ambient_relative_humidity: float
    contact_heat_transfer_w_m2k: float
    outside_heat_transfer_w_m2k: float
    latent_heat_j_kg: float = 2_256_000.0
    vapour_viscosity_pa_s: float = 1.3e-5
    max_time_step_s: float = 1.0
    max_steps: int = 2_000_000
    sand_property_table: tuple[tuple[float, float, float], ...] | None = None

    def validate(self) -> None:
        positive = {
            "thickness": self.thickness_m,
            "dry bulk density": self.dry_bulk_density_kg_m3,
            "sand specific heat": self.sand_cp_j_kgk,
            "sand conductivity": self.sand_k_w_mk,
            "latent heat": self.latent_heat_j_kg,
            "vapour viscosity": self.vapour_viscosity_pa_s,
            "maximum timestep": self.max_time_step_s,
            "contact heat-transfer coefficient": self.contact_heat_transfer_w_m2k,
            "outside heat-transfer coefficient": self.outside_heat_transfer_w_m2k,
        }
        if any(not math.isfinite(value) or value <= 0 for value in positive.values()):
            raise ValueError("These model inputs must be finite and greater than zero: " + ", ".join(positive))
        if not isinstance(self.cell_count, int) or not 3 <= self.cell_count <= 500:
            raise ValueError("Cell count must be an integer from 3 to 500.")
        if not 0 < self.porosity < 1:
            raise ValueError("Porosity must be between 0 and 1.")
        if not math.isfinite(self.intrinsic_permeability_m2) or self.intrinsic_permeability_m2 < 0:
            raise ValueError("Intrinsic permeability must be finite and non-negative in m².")
        if not 0 <= self.initial_moisture_kg_per_kg_dry_sand <= 0.5:
            raise ValueError("Initial mobile moisture must be from 0 to 0.5 kg mobile water per kg dry sand.")
        if not 0 <= self.ambient_relative_humidity <= 1:
            raise ValueError("Ambient relative humidity must be from 0 to 1.")
        if any(not math.isfinite(t) or t < 0 for t in (self.initial_temperature_c, self.ambient_temperature_c)):
            raise ValueError("This prototype does not model ice; initial and ambient temperatures must be at least 0 °C.")
        if self.ambient_temperature_c > 373.946:
            raise ValueError("Outside temperature must not exceed the IF97 saturation limit used for ambient RH (373.946 °C).")
        if not isinstance(self.max_steps, int) or self.max_steps < 1:
            raise ValueError("Maximum step count must be a positive integer.")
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


@dataclass(frozen=True)
class MoistureColumnSample:
    time_s: float
    x_m: float
    temperature_c: float
    liquid_water_kg_m3: float
    vapour_water_kg_m3: float
    vapour_partial_pressure_pa: float
    local_evaporation_kg_m3_s: float
    local_condensation_kg_m3_s: float
    vented_net_water_kg_m2_s: float
    cumulative_vented_net_water_kg_m2: float


@dataclass(frozen=True)
class MoistureColumnResult:
    samples: tuple[MoistureColumnSample, ...]
    cell_width_m: float
    internal_steps: int
    rejected_transport_trials: int
    initial_water_kg_m2: float
    final_water_kg_m2: float
    cumulative_vented_net_water_kg_m2: float
    water_balance_error_kg_m2: float
    initial_energy_j_m2: float
    final_energy_j_m2: float
    net_boundary_heat_j_m2: float
    vented_vapour_energy_j_m2: float
    energy_balance_error_j_m2: float
    config: MoistureColumnConfig


def estimate_moisture_column_steps(
    boundary_times_s: Sequence[float], config: MoistureColumnConfig
) -> tuple[int, float]:
    """Estimate time steps using the requested maximum step size.

    Heat conduction and water-vapour diffusion are solved implicitly; the
    estimate is not constrained by a Fourier or Darcy explicit stability
    limit. Nonlinear Picard iterations may still reject a step.
    """
    config.validate()
    if len(boundary_times_s) < 2:
        raise ValueError("Provide at least two boundary timestamps to estimate this run.")
    times = [float(value) for value in boundary_times_s]
    if any(not math.isfinite(value) for value in times):
        raise ValueError("Boundary times must be finite.")
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("Boundary times must be strictly increasing in seconds.")

    count = sum(max(1, math.ceil((end - start) / config.max_time_step_s))
                for start, end in zip(times, times[1:]))
    return count, config.max_time_step_s


def _solve_tridiagonal(lower, diagonal, upper, rhs):
    """Solve a diagonally dominant tridiagonal system in O(n) memory/time."""
    n = len(diagonal)
    c = [0.0] * n
    d = [0.0] * n
    if n == 0:
        return []
    pivot = diagonal[0]
    if not math.isfinite(pivot) or pivot <= 0:
        raise ArithmeticError("Implicit transport matrix has a non-positive first pivot.")
    c[0] = upper[0] / pivot if n > 1 else 0.0
    d[0] = rhs[0] / pivot
    for i in range(1, n):
        pivot = diagonal[i] - lower[i - 1] * c[i - 1]
        if not math.isfinite(pivot) or pivot <= 0:
            raise ArithmeticError(f"Implicit transport matrix has a non-positive pivot at cell {i}.")
        c[i] = upper[i] / pivot if i < n - 1 else 0.0
        d[i] = (rhs[i] - lower[i - 1] * d[i - 1]) / pivot
    result = [0.0] * n
    result[-1] = d[-1]
    for i in range(n - 2, -1, -1):
        result[i] = d[i] - c[i] * result[i + 1]
    if any(not math.isfinite(value) for value in result):
        raise ArithmeticError("Implicit transport solve produced a non-finite state.")
    return result


def _implicit_heat_step(old_temperature, boundary_temperature, dt, dx, config):
    """Backward-Euler finite-volume heat step with Picard property updates."""
    n = len(old_temperature)
    rho = config.dry_bulk_density_kg_m3
    guess = list(old_temperature)
    old_h = [_sensible_energy_density(value, config) for value in old_temperature]
    for _ in range(40):
        props = [_cp_k_at(value, config) for value in guess]
        conductivities = [item[1] for item in props]
        face_g = [0.0] * (n + 1)
        face_g[0] = 1.0 / (1.0 / config.contact_heat_transfer_w_m2k + dx / (2.0 * conductivities[0]))
        for face in range(1, n):
            k_face = 2.0 * conductivities[face - 1] * conductivities[face] / max(
                conductivities[face - 1] + conductivities[face], 1e-300)
            face_g[face] = k_face / dx
        face_g[-1] = config.outside_heat_transfer_w_m2k

        capacity = []
        for i, trial in enumerate(guess):
            delta = trial - old_temperature[i]
            secant_cp = (( _sensible_energy_density(trial, config) - old_h[i]) / delta
                         if abs(delta) > 1e-9 else rho * _cp_k_at(trial, config)[0])
            capacity.append(max(secant_cp * dx, 1e-12))
        diagonal = [capacity[i] / dt + face_g[i] + face_g[i + 1] for i in range(n)]
        lower = [-face_g[i] for i in range(1, n)]
        upper = [-face_g[i] for i in range(1, n)]
        rhs = [capacity[i] / dt * old_temperature[i] for i in range(n)]
        rhs[0] += face_g[0] * boundary_temperature
        rhs[-1] += face_g[-1] * config.ambient_temperature_c
        updated = _solve_tridiagonal(lower, diagonal, upper, rhs)
        if min(updated) < 0:
            raise ValueError("Implicit heat update fell below 0 °C; this model does not include freezing.")
        error = max(abs(a - b) for a, b in zip(updated, guess))
        guess = updated
        if error <= 1e-7:
            return guess
    raise ArithmeticError("Implicit heat-property iteration did not converge within 40 iterations.")


def _implicit_vapour_step(old_vapour, temperature, ambient_vapour_density, dt, dx, config):
    """Backward-Euler Darcy diffusion of water vapour with positivity-preserving Picard."""
    n = len(old_vapour)
    permeability = config.intrinsic_permeability_m2
    if permeability == 0:
        return list(old_vapour), 0.0
    guess = list(old_vapour)
    gas_constant = R_WATER_VAPOUR
    for _ in range(40):
        # Linearize rho_v * grad(p_v) at the current iterate. The resulting
        # diffusion operator is conservative and has an M-matrix structure.
        conductance = []
        for i in range(n - 1):
            rho_face = max(0.5 * (guess[i] + guess[i + 1]) / config.porosity, 1e-20)
            t_face = 0.5 * (temperature[i] + temperature[i + 1]) + 273.15
            conductance.append(permeability / config.vapour_viscosity_pa_s
                               * rho_face * gas_constant * t_face / config.porosity / dx)
        rho_boundary = max(0.5 * (guess[-1] + ambient_vapour_density) / config.porosity, 1e-20)
        boundary_t = 0.5 * (temperature[-1] + config.ambient_temperature_c) + 273.15
        outlet_g = permeability / config.vapour_viscosity_pa_s * rho_boundary * gas_constant * boundary_t / config.porosity / (0.5 * dx)
        diagonal = [1.0] * n
        rhs = list(old_vapour)
        lower = [0.0] * (n - 1)
        upper = [0.0] * (n - 1)
        for i, g in enumerate(conductance):
            a = dt * g / dx
            diagonal[i] += a
            diagonal[i + 1] += a
            upper[i] = -a
            lower[i] = -a
        outlet_a = dt * outlet_g / dx
        diagonal[-1] += outlet_a
        rhs[-1] += outlet_a * ambient_vapour_density
        updated = _solve_tridiagonal(lower, diagonal, upper, rhs)
        if min(updated) < -1e-14:
            raise ArithmeticError("Implicit vapour transport produced a negative concentration.")
        updated = [max(0.0, value) for value in updated]
        error = max(abs(a - b) / max(1e-12, abs(a), abs(b)) for a, b in zip(updated, guess))
        guess = updated
        if error <= 1e-7:
            # Positive value is net mass leaving the sand per unit area.
            vent_rate = outlet_g * (guess[-1] - ambient_vapour_density)
            return guess, vent_rate
    raise ArithmeticError("Implicit Darcy vapour iteration did not converge within 40 iterations.")


def _equilibrate_local_water(
    temperature_c: float,
    liquid_kg_m3: float,
    vapour_kg_m3: float,
    *,
    porosity: float,
    volumetric_heat_capacity_j_m3k: float,
    latent_heat_j_kg: float,
    config: MoistureColumnConfig | None = None,
) -> tuple[float, float, float, float]:
    """Equilibrate liquid/vapour while conserving local water and enthalpy."""
    total = liquid_kg_m3 + vapour_kg_m3
    t0 = temperature_c + 273.15
    sensible = ((lambda temperature_c: _sensible_energy_density(temperature_c, config))
                if config is not None else
                (lambda temperature_c: volumetric_heat_capacity_j_m3k * (temperature_c + 273.15)))
    target = sensible(temperature_c) + latent_heat_j_kg * vapour_kg_m3

    def vapour_at(temp_k: float) -> float:
        # Above the critical point there is no liquid-vapour saturation line;
        # any free liquid is treated as vapour in this simplified model.
        if temp_k >= 647.096:
            return total
        return min(total, porosity * saturation_pressure_if97_pa(temp_k) / (R_WATER_VAPOUR * temp_k))

    def residual(temp_k: float) -> float:
        return sensible(temp_k - 273.15) + latent_heat_j_kg * vapour_at(temp_k) - target

    # The heat capacity term makes this residual monotone. The bracket permits
    # all available water to change phase without allowing a negative absolute T.
    cp_floor = (min(row[1] for row in config.sand_property_table)
                if config is not None and config.sand_property_table else
                (config.sand_cp_j_kgk if config is not None else volumetric_heat_capacity_j_m3k))
    density = config.dry_bulk_density_kg_m3 if config is not None else 1.0
    span = latent_heat_j_kg * total / (density * cp_floor)
    low, high = max(273.15, t0 - span - 1.0), t0 + span + 1.0
    f_low, f_high = residual(low), residual(high)
    if f_low > 1e-7 or f_high < -1e-7:
        raise ArithmeticError("Could not bracket local phase-equilibrium energy balance.")
    for _ in range(55):
        mid = (low + high) * 0.5
        if residual(mid) > 0:
            high = mid
        else:
            low = mid
    t_new = (low + high) * 0.5
    vapour_new = vapour_at(t_new)
    liquid_new = max(0.0, total - vapour_new)
    evaporated = max(0.0, liquid_kg_m3 - liquid_new)
    condensed = max(0.0, liquid_new - liquid_kg_m3)
    return t_new - 273.15, liquid_new, vapour_new, evaporated - condensed


def _pressure_from_vapour(vapour_kg_m3: float, temperature_c: float, porosity: float) -> float:
    temp_k = temperature_c + 273.15
    return max(0.0, vapour_kg_m3) * R_WATER_VAPOUR * temp_k / porosity


def _cp_k_at(temperature_c: float, config: MoistureColumnConfig) -> tuple[float, float]:
    if config.sand_property_table is None:
        return config.sand_cp_j_kgk, config.sand_k_w_mk
    rows = config.sand_property_table
    if temperature_c <= rows[0][0]:
        return rows[0][1], rows[0][2]
    if temperature_c >= rows[-1][0]:
        return rows[-1][1], rows[-1][2]
    for left, right in zip(rows[:-1], rows[1:]):
        if left[0] <= temperature_c <= right[0]:
            fraction = (temperature_c - left[0]) / (right[0] - left[0])
            return (left[1] + fraction * (right[1] - left[1]),
                    left[2] + fraction * (right[2] - left[2]))
    raise ArithmeticError("Could not interpolate sand property table.")


def _sensible_energy_density(temperature_c: float, config: MoistureColumnConfig) -> float:
    if config.sand_property_table is None:
        return config.dry_bulk_density_kg_m3 * config.sand_cp_j_kgk * (temperature_c + 273.15)
    rows = config.sand_property_table
    cp0 = rows[0][1]
    integral = cp0 * (273.15 + min(temperature_c, rows[0][0]))
    for left, right in zip(rows[:-1], rows[1:]):
        span = min(max(temperature_c - left[0], 0.0), right[0] - left[0])
        slope = (right[1] - left[1]) / (right[0] - left[0])
        integral += left[1] * span + 0.5 * slope * span * span
    integral += rows[-1][1] * max(temperature_c - rows[-1][0], 0.0)
    return config.dry_bulk_density_kg_m3 * integral


def _sensible_energy_density_array(temperature_c, config: MoistureColumnConfig):
    """Vectorized counterpart used by the cellwise equilibrium closure."""
    temperature = np.asarray(temperature_c, dtype=float)
    if config.sand_property_table is None:
        return config.dry_bulk_density_kg_m3 * config.sand_cp_j_kgk * (temperature + 273.15)
    rows = np.asarray(config.sand_property_table, dtype=float)
    knots, cp = rows[:, 0], rows[:, 1]
    cumulative = np.zeros(len(rows), dtype=float)
    cumulative[0] = cp[0] * (273.15 + knots[0])
    for i in range(len(rows) - 1):
        cumulative[i + 1] = cumulative[i] + 0.5 * (cp[i] + cp[i + 1]) * (knots[i + 1] - knots[i])
    clipped = np.clip(temperature, knots[0], knots[-1])
    index = np.clip(np.searchsorted(knots, clipped, side="right") - 1, 0, len(knots) - 2)
    span = clipped - knots[index]
    slope = (cp[index + 1] - cp[index]) / (knots[index + 1] - knots[index])
    integral = cumulative[index] + cp[index] * span + 0.5 * slope * span * span
    integral = np.where(temperature < knots[0], cp[0] * (273.15 + temperature), integral)
    integral = np.where(temperature > knots[-1], cumulative[-1] + cp[-1] * (temperature - knots[-1]), integral)
    return config.dry_bulk_density_kg_m3 * integral


def _saturation_pressure_if97_array(temperature_k):
    """Vectorized IF97 Region 4 saturation pressure for local flash solves."""
    temp = np.asarray(temperature_k, dtype=float)
    n1, n2 = 0.11670521452767e4, -0.72421316703206e6
    n3, n4, n5 = -0.17073846940092e2, 0.12020824702470e5, -0.32325550322333e7
    n6, n7, n8 = 0.14915108613530e2, -0.48232657361591e4, 0.40511340542057e6
    n9, n10 = -0.23855557567849, 0.65017534844798e3
    theta = temp + n9 / (temp - n10)
    a = theta * theta + n1 * theta + n2
    b = n3 * theta * theta + n4 * theta + n5
    c = n6 * theta * theta + n7 * theta + n8
    disc = np.maximum(0.0, b * b - 4.0 * a * c)
    return 1e6 * (2.0 * c / (-b + np.sqrt(disc))) ** 4


def _equilibrate_fields(temperature_c, liquid_kg_m3, vapour_kg_m3, config: MoistureColumnConfig):
    """Vectorized local flash: conserve cell water and sensible + latent energy."""
    temperature = np.asarray(temperature_c, dtype=float)
    liquid = np.asarray(liquid_kg_m3, dtype=float)
    vapour = np.asarray(vapour_kg_m3, dtype=float)
    total = liquid + vapour
    target = _sensible_energy_density_array(temperature, config) + config.latent_heat_j_kg * vapour
    density = config.dry_bulk_density_kg_m3
    cp_floor = (min(row[1] for row in config.sand_property_table)
                if config.sand_property_table else config.sand_cp_j_kgk)
    span = config.latent_heat_j_kg * total / (density * cp_floor)
    low = np.maximum(273.15, temperature + 273.15 - span - 1.0)
    high = temperature + 273.15 + span + 1.0

    def vapor_at(temp_k):
        safe_temp = np.minimum(temp_k, 647.096)
        sat = config.porosity * _saturation_pressure_if97_array(safe_temp) / (R_WATER_VAPOUR * safe_temp)
        return np.where(temp_k >= 647.096, total, np.minimum(total, sat))

    def residual(temp_k):
        return (_sensible_energy_density_array(temp_k - 273.15, config)
                + config.latent_heat_j_kg * vapor_at(temp_k) - target)

    rlow, rhigh = residual(low), residual(high)
    if np.any(rlow > 1e-7) or np.any(rhigh < -1e-7):
        raise ArithmeticError("Could not bracket vectorized local phase-equilibrium energy balance.")
    for _ in range(48):
        middle = 0.5 * (low + high)
        positive = residual(middle) > 0
        high = np.where(positive, middle, high)
        low = np.where(positive, low, middle)
    new_temperature = 0.5 * (low + high) - 273.15
    new_vapour = vapor_at(0.5 * (low + high))
    new_liquid = np.maximum(0.0, total - new_vapour)
    if not all(np.all(np.isfinite(values)) for values in (new_temperature, new_liquid, new_vapour)):
        raise ArithmeticError("Local phase-equilibrium solve produced a non-finite state.")
    return new_temperature, new_liquid, new_vapour


def _temperature_from_sensible_energy(energy_density: float, config: MoistureColumnConfig) -> float:
    if energy_density < _sensible_energy_density(0.0, config) - 1e-8:
        raise ArithmeticError("Thermal update would cool sand below 0 °C; this prototype does not model ice.")
    low = 0.0
    high = max(1.0, config.sand_property_table[-1][0] + 1.0 if config.sand_property_table else 1.0)
    for _ in range(40):
        if _sensible_energy_density(high, config) >= energy_density:
            break
        high *= 2.0
    else:
        raise ArithmeticError("Could not bracket temperature from sensible enthalpy.")
    for _ in range(55):
        mid = 0.5 * (low + high)
        if _sensible_energy_density(mid, config) < energy_density:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


def simulate_moisture_column(
    boundary_times_s: Sequence[float],
    interface_temperatures_c: Sequence[float],
    config: MoistureColumnConfig,
) -> MoistureColumnResult:
    """Simulate a planar 1 m² sand column with a measured thermal boundary.

    The supplied interface temperature is imposed through a finite contact
    conductance. The outer boundary loses heat by convection to the specified
    ambient. Gas is treated as water vapour alone; the outer partial-pressure
    boundary is set from ambient RH. Positive vent rate means flow out.
    """
    config.validate()
    n = len(boundary_times_s)
    if n < 2 or len(interface_temperatures_c) != n:
        raise ValueError("Provide at least two aligned boundary time/temperature samples.")
    if any(not math.isfinite(float(x)) for x in (*boundary_times_s, *interface_temperatures_c)):
        raise ValueError("Boundary times and temperatures must be finite.")
    if any(b <= a for a, b in zip(boundary_times_s, boundary_times_s[1:])):
        raise ValueError("Boundary times must be strictly increasing in seconds.")
    if any(t < 0 for t in interface_temperatures_c):
        raise ValueError("Interface temperature cannot be below 0 °C; the prototype does not model ice.")

    dx = config.thickness_m / config.cell_count
    rho_cp = config.dry_bulk_density_kg_m3 * config.sand_cp_j_kgk
    dt_limit = config.max_time_step_s
    if not math.isfinite(dt_limit) or dt_limit <= 0:
        raise ValueError("Maximum timestep must be finite and positive.")

    t = [config.initial_temperature_c] * config.cell_count
    liquid = [config.dry_bulk_density_kg_m3 * config.initial_moisture_kg_per_kg_dry_sand] * config.cell_count
    ambient_k = config.ambient_temperature_c + 273.15
    ambient_pv = config.ambient_relative_humidity * saturation_pressure_if97_pa(ambient_k)
    initial_k = config.initial_temperature_c + 273.15
    initial_pv = ambient_pv
    vapour = [config.porosity * initial_pv / (R_WATER_VAPOUR * initial_k)] * config.cell_count
    # Initialize pore vapour at the specified relative humidity and the initial
    # sand temperature; exterior RH remains an independent vent boundary.
    initial_water = sum((liquid[i] + vapour[i]) * dx for i in range(config.cell_count))
    initial_energy = sum((_sensible_energy_density(t[i], config) + config.latent_heat_j_kg * vapour[i]) * dx for i in range(config.cell_count))
    total_vented = 0.0
    vented_since_output = 0.0
    total_heat = 0.0
    step_count = 0
    rejected_transport_trials = 0
    snapshots: list[MoistureColumnSample] = []
    evaporated_since_output = [0.0] * config.cell_count
    condensed_since_output = [0.0] * config.cell_count
    last_saved_time = float(boundary_times_s[0])

    def boundary_temp(time_s: float, seg: int) -> float:
        ta, tb = boundary_times_s[seg], boundary_times_s[seg + 1]
        ratio = min(1.0, max(0.0, (time_s - ta) / (tb - ta)))
        return interface_temperatures_c[seg] + ratio * (interface_temperatures_c[seg + 1] - interface_temperatures_c[seg])

    def save(time_s: float) -> None:
        nonlocal last_saved_time, vented_since_output
        elapsed = time_s - last_saved_time
        vent_interval_rate = vented_since_output / elapsed if elapsed > 0 else 0.0
        for i in range(config.cell_count):
            x = (i + 0.5) * dx
            p = _pressure_from_vapour(vapour[i], t[i], config.porosity)
            snapshots.append(MoistureColumnSample(
                time_s=time_s, x_m=x, temperature_c=t[i], liquid_water_kg_m3=liquid[i],
                vapour_water_kg_m3=vapour[i], vapour_partial_pressure_pa=p,
                local_evaporation_kg_m3_s=evaporated_since_output[i] / elapsed if elapsed > 0 else 0.0,
                local_condensation_kg_m3_s=condensed_since_output[i] / elapsed if elapsed > 0 else 0.0,
                vented_net_water_kg_m2_s=vent_interval_rate,
                cumulative_vented_net_water_kg_m2=total_vented,
            ))
            evaporated_since_output[i] = 0.0
            condensed_since_output[i] = 0.0
        last_saved_time = time_s
        vented_since_output = 0.0

    save(float(boundary_times_s[0]))
    for seg in range(n - 1):
        start, end = float(boundary_times_s[seg]), float(boundary_times_s[seg + 1])
        interval = end - start
        base_dt = dt_limit
        elapsed = 0.0
        time_tolerance = max(1e-15, interval * 1e-14)
        while interval - elapsed > time_tolerance:
            if step_count >= config.max_steps:
                raise ValueError(f"Simulation needs more than {config.max_steps:,} internal steps; increase mesh spacing or max timestep, or review permeability.")
            dt = min(base_dt, interval - elapsed)
            time_now = start + elapsed
            t_boundary = boundary_temp(time_now + dt, seg)
            old_t = t[:]
            old_vapour = vapour[:]

            # Backward-Euler heat conduction and Picard-linearized Darcy
            # diffusion remove the explicit Fourier and vapour-outflow limits.
            # Local flash equilibrium still closes liquid/vapour partition
            # after the conservative transport updates.
            t = _implicit_heat_step(old_t, t_boundary, dt, dx, config)
            face_flux = [0.0] * (config.cell_count + 1)
            _cp_first, k_first = _cp_k_at(t[0], config)
            h_first = 1.0 / (1.0 / config.contact_heat_transfer_w_m2k + dx / (2.0 * k_first))
            face_flux[0] = h_first * (t_boundary - t[0])
            for i in range(1, config.cell_count):
                _cp_left, k_left = _cp_k_at(t[i - 1], config)
                _cp_right, k_right = _cp_k_at(t[i], config)
                k_face = 2.0 * k_left * k_right / max(k_left + k_right, 1e-300)
                face_flux[i] = k_face * (t[i - 1] - t[i]) / dx
            face_flux[-1] = config.outside_heat_transfer_w_m2k * (t[-1] - config.ambient_temperature_c)
            total_heat += (face_flux[0] - face_flux[-1]) * dt

            ambient_vapour_bulk = config.porosity * ambient_pv / (R_WATER_VAPOUR * ambient_k)
            vapour, vent_rate = _implicit_vapour_step(
                old_vapour, t, ambient_vapour_bulk, dt, dx, config)
            vent_step = vent_rate * dt
            total_vented += vent_step
            vented_since_output += vent_step

            new_t, new_liquid, new_vapour = _equilibrate_fields(t, liquid, vapour, config)
            liquid_delta = new_liquid - np.asarray(liquid, dtype=float)
            for i, change in enumerate(liquid_delta):
                condensed_since_output[i] += max(0.0, float(change))
                evaporated_since_output[i] += max(0.0, -float(change))
            t, liquid, vapour = new_t.tolist(), new_liquid.tolist(), new_vapour.tolist()
            step_count += 1
            elapsed += dt
        # Snap the accumulated explicit steps to the saved boundary time.
        elapsed = interval
        save(end)

    final_water = sum((liquid[i] + vapour[i]) * dx for i in range(config.cell_count))
    water_error = final_water + total_vented - initial_water
    final_energy = sum((_sensible_energy_density(t[i], config) + config.latent_heat_j_kg * vapour[i]) * dx for i in range(config.cell_count))
    vent_energy = config.latent_heat_j_kg * total_vented
    energy_error = final_energy - initial_energy - total_heat + vent_energy
    return MoistureColumnResult(
        samples=tuple(snapshots), cell_width_m=dx, internal_steps=step_count,
        rejected_transport_trials=rejected_transport_trials,
        initial_water_kg_m2=initial_water, final_water_kg_m2=final_water,
        cumulative_vented_net_water_kg_m2=total_vented,
        water_balance_error_kg_m2=water_error,
        initial_energy_j_m2=initial_energy, final_energy_j_m2=final_energy,
        net_boundary_heat_j_m2=total_heat, vented_vapour_energy_j_m2=vent_energy,
        energy_balance_error_j_m2=energy_error, config=config,
    )
