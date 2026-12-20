"""Local energy-residual estimate for an explicitly defined control volume.

This is an accounting helper, not a coupled porous-media solver. It can estimate
an evaporation potential only when a user supplies the net conductive heat flux,
local temperature history, control-volume thickness, recipe properties, and
remaining water inventory. It does not locate condensation or calculate gas
transport. Results must be labelled as a bounded screening estimate.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence


@dataclass(frozen=True)
class PhaseChangePoint:
    time_s: float
    temperature_c: float
    sensible_storage_w_m2: float
    net_heat_w_m2: float
    phase_energy_residual_w_m2: float
    evaporation_potential_kg_m2_s: float
    condensation_equivalent_kg_m2_s: float
    cumulative_evaporated_kg_m2: float
    water_limited: bool


def estimate_evaporation_potential(
    times_s: Sequence[float],
    temperatures_c: Sequence[float],
    *,
    heat_flux_in_w_m2: Sequence[float],
    heat_flux_out_w_m2: Sequence[float],
    control_volume_thickness_m: float,
    bulk_density_kg_m3: float,
    specific_heat_j_kgk: float,
    initial_water_kg_m2: float,
    latent_heat_j_kg: float = 2_256_000.0,
    evaporation_threshold_c: float = 100.0,
) -> list[PhaseChangePoint]:
    """Estimate local evaporation potential from a 1-D energy residual.

    q_phase = q_in - q_out - rho*cp*thickness*dT/dt

    Positive residual above the selected threshold is assigned to vaporization,
    limited by available water. Condensation, gas flow, pressure, clay-bound
    water, temperature-dependent properties, and spatial cross-flow are omitted.
    The caller must not treat this as the coupled steam-generation solution.
    """
    n = len(times_s)
    if n < 2 or len(temperatures_c) != n or len(heat_flux_in_w_m2) != n or len(heat_flux_out_w_m2) != n:
        raise ValueError("Provide at least two aligned time, temperature, and heat-flux samples.")
    if min(control_volume_thickness_m, bulk_density_kg_m3, specific_heat_j_kgk, latent_heat_j_kg) <= 0:
        raise ValueError("Thickness, density, specific heat, and latent heat must be positive.")
    if initial_water_kg_m2 < 0:
        raise ValueError("Initial water inventory cannot be negative.")
    scalars = [control_volume_thickness_m, bulk_density_kg_m3, specific_heat_j_kgk,
               initial_water_kg_m2, latent_heat_j_kg, evaporation_threshold_c]
    arrays = [times_s, temperatures_c, heat_flux_in_w_m2, heat_flux_out_w_m2]
    if any(not math.isfinite(value) for value in scalars) or any(
        not math.isfinite(float(value)) for values in arrays for value in values
    ):
        raise ValueError("All inputs must be finite numbers.")
    if any(b <= a for a, b in zip(times_s, times_s[1:])):
        raise ValueError("Times must be strictly increasing in seconds.")

    remaining = initial_water_kg_m2
    cumulative = 0.0
    output = []
    rho_cp_dz = bulk_density_kg_m3 * specific_heat_j_kgk * control_volume_thickness_m
    for i, (time_s, temp_c, q_in, q_out) in enumerate(zip(times_s, temperatures_c, heat_flux_in_w_m2, heat_flux_out_w_m2)):
        if i == 0:
            rate = (temperatures_c[1] - temperatures_c[0]) / (times_s[1] - times_s[0])
            interval = times_s[1] - times_s[0]
        elif i == n - 1:
            rate = (temperatures_c[-1] - temperatures_c[-2]) / (times_s[-1] - times_s[-2])
            interval = times_s[-1] - times_s[-2]
        else:
            rate = (temperatures_c[i + 1] - temperatures_c[i - 1]) / (times_s[i + 1] - times_s[i - 1])
            interval = min(times_s[i] - times_s[i - 1], times_s[i + 1] - times_s[i])
        sensible = rho_cp_dz * rate
        net = q_in - q_out
        phase_residual = net - sensible
        energy_residual = max(0.0, phase_residual) if temp_c >= evaporation_threshold_c else 0.0
        potential = energy_residual / latent_heat_j_kg
        condensation_equivalent = max(0.0, -phase_residual) / latent_heat_j_kg if temp_c < evaporation_threshold_c else 0.0
        demand = potential * interval
        limited = demand > remaining
        if limited and interval > 0:
            potential = remaining / interval
            demand = remaining
        remaining = max(0.0, remaining - demand)
        cumulative += demand
        output.append(PhaseChangePoint(time_s, temp_c, sensible, net, phase_residual,
                                       potential, condensation_equivalent, cumulative, limited))
    return output
