"""Unstructured tetrahedral heat, vapour and optional Richards transport.

This independently implemented research solver uses cell-centred finite volumes,
least-squares nonorthogonal face corrections and sequential phase equilibration.
All temperatures are Celsius and all geometry is in SI units.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve

from .moisture_solver_1d import R_WATER_VAPOUR
from .moisture_solver_3d import _equilibrate_fields, _psat_if97_array, _sand_cp_k, _sensible_energy_density
from .richards_transport import RichardsTransport


@dataclass(frozen=True)
class RichardsMaterial:
    porosity: float
    residual_water_content: float
    van_genuchten_alpha_per_m: float
    van_genuchten_n: float
    saturated_hydraulic_conductivity_m_s: float
    mualem_l: float = 0.5
    max_time_step_s: float = 1.0

    def validate(self):
        values = (self.porosity, self.residual_water_content, self.van_genuchten_alpha_per_m,
                  self.van_genuchten_n, self.saturated_hydraulic_conductivity_m_s,
                  self.mualem_l, self.max_time_step_s)
        if (not np.all(np.isfinite(values)) or not 0 < self.residual_water_content < self.porosity < 1
                or self.van_genuchten_alpha_per_m <= 0 or self.van_genuchten_n <= 1
                or self.saturated_hydraulic_conductivity_m_s <= 0
                or not 0 <= self.mualem_l <= 2 or self.max_time_step_s <= 0):
            raise ValueError("Invalid Richards material parameters.")


@dataclass(frozen=True)
class TetraMoistureResult:
    times_s: np.ndarray
    temperature_c: np.ndarray
    liquid_water_kg_m3: np.ndarray
    vapour_water_kg_m3: np.ndarray
    vapour_partial_pressure_pa: np.ndarray
    evaporation_kg_m3_s: np.ndarray
    condensation_kg_m3_s: np.ndarray
    water_balance_error_kg: float
    energy_balance_error_j: float
    internal_steps: int
    richards_internal_steps: int


def _solve(matrix, rhs):
    value = spsolve(matrix.tocsc(), rhs)
    if np.any(~np.isfinite(value)):
        raise ArithmeticError("Unstructured finite-volume solve produced a non-finite state.")
    return value


def simulate_tetra_moisture(mesh, times_s, hot_temperature_c, config, *, hot_tags,
                            ambient_tags=(), vapour_pressure_by_tag=None, richards=None):
    """Solve a tagged tetrahedral sand domain.

    Hot and ambient tags use Robin heat transfer. Other faces are insulated.
    Vapour is sealed except on tags in `vapour_pressure_by_tag`, whose values
    are scalar Pa or histories aligned with `times_s`. Liquid boundaries are
    closed. The optional Richards material is isotropic.
    """
    config.validate()
    times = np.asarray(times_s, dtype=float)
    hot = np.asarray(hot_temperature_c, dtype=float)
    if (times.ndim != 1 or len(times) < 2 or np.any(~np.isfinite(times))
            or np.any(np.diff(times) <= 0) or hot.shape != times.shape
            or np.any(~np.isfinite(hot)) or np.any(hot < 0)):
        raise ValueError("Provide increasing times and one non-negative hot temperature per time.")
    if mesh.quality()["max_nonorthogonality_deg"] > 80:
        raise ValueError("Mesh has faces above 80 degrees nonorthogonality. Improve the mesh before solving.")
    hot_tags, ambient_tags = set(hot_tags), set(ambient_tags)
    available = set(mesh.tags.tolist())
    if not hot_tags or hot_tags & ambient_tags or not (hot_tags | ambient_tags) <= available:
        raise ValueError("Select existing, distinct hot and ambient boundary tags.")
    pressure = {}
    for tag, values in (vapour_pressure_by_tag or {}).items():
        values = np.broadcast_to(np.asarray(values, dtype=float), times.shape).copy()
        if tag not in available or np.any(~np.isfinite(values)) or np.any(values < 0):
            raise ValueError("Vapour boundary tags and pressure histories must be valid.")
        pressure[tag] = values
    n = len(mesh.volumes)
    if n * len(times) * 6 * 8 > 256 * 1024**2:
        raise ValueError("Unstructured output exceeds 256 MiB. Reduce cells or saved times.")
    if config.permeability_xyz_m2 is not None:
        raise ValueError("Unstructured transport currently requires scalar isotropic permeability.")
    if richards is not None:
        richards.validate()
        if not np.isclose(richards.porosity, config.porosity):
            raise ValueError("Richards and thermal porosity must match.")
        liquid_solver = RichardsTransport(
            richards, mesh.volumes, mesh.i, mesh.j, mesh.area, mesh.distance,
            mesh.centres[mesh.j, 2] - mesh.centres[mesh.i, 2],
            np.full(len(mesh.i), richards.saturated_hydraulic_conductivity_m_s),
            normal_gradient=lambda head, _dz: mesh.normal_gradient @ head + mesh.normal[:, 2],
            jacobian_sparsity=(abs(mesh.incidence) @ abs(mesh.normal_gradient)
                               + abs(mesh.incidence) @ abs(mesh.incidence.T) + diags(np.ones(n))),
        )
    else:
        liquid_solver = None
    t = np.full(n, config.initial_temperature_c, dtype=float)
    liquid = np.full(n, config.dry_bulk_density_kg_m3 * config.initial_moisture_kg_per_kg_dry_sand)
    if liquid_solver is not None and np.any(liquid / 1000 > config.porosity):
        raise ValueError("Initial liquid exceeds pore volume.")
    ambient_k = config.ambient_temperature_c + 273.15
    ambient_p = config.ambient_relative_humidity * float(_psat_if97_array(np.asarray(ambient_k)))
    vapour = np.full(n, config.porosity * ambient_p / (R_WATER_VAPOUR * ambient_k))
    volume = mesh.volumes
    initial_water = float(volume @ (liquid + vapour))
    initial_energy = float(volume @ (_sensible_energy_density(config, t) + config.latent_heat_j_kg * vapour))
    shape = (len(times), n)
    ts, ls, vs, ps, ev, co = (np.zeros(shape) for _ in range(6))
    ts[0], ls[0], vs[0] = t, liquid, vapour
    ps[0] = vapour * R_WATER_VAPOUR * (t + 273.15) / config.porosity
    heat_total = water_out = 0.0
    steps = liquid_steps = 0
    B, G = mesh.incidence, mesh.normal_gradient
    bi = mesh.boundary_i
    hot_mask = np.isin(mesh.tags, list(hot_tags))
    ambient_mask = np.isin(mesh.tags, list(ambient_tags))
    for frame, duration in enumerate(np.diff(times), start=1):
        elapsed = 0.0
        evap_mass, cond_mass = np.zeros(n), np.zeros(n)
        while duration - elapsed > max(1e-14, duration * 1e-13):
            if steps >= config.max_steps:
                raise ValueError("Unstructured run exceeded its time-step limit.")
            dt = min(config.max_time_step_s, duration - elapsed)
            f = (elapsed + dt) / duration
            hot_value = hot[frame-1] + f * (hot[frame] - hot[frame-1])
            old_t, guess = t.copy(), t.copy()
            old_h = _sensible_energy_density(config, old_t)
            for _ in range(40):
                cp, k = _sand_cp_k(config, guess)
                delta = guess - old_t
                secant = config.dry_bulk_density_kg_m3 * cp
                np.divide(_sensible_energy_density(config, guess) - old_h, delta,
                          out=secant, where=np.abs(delta) > 1e-8)
                storage = volume * secant / dt
                kf = 2 * k[mesh.i] * k[mesh.j] / (k[mesh.i] + k[mesh.j])
                bg = np.zeros(len(bi))
                bt = np.zeros(len(bi))
                for mask, h, temp in ((hot_mask, config.hot_face_contact_w_m2k, hot_value),
                                      (ambient_mask, config.outside_heat_transfer_w_m2k, config.ambient_temperature_c)):
                    bg[mask] = mesh.boundary_area[mask] / (1/h + mesh.boundary_distance[mask] / k[bi[mask]])
                    bt[mask] = temp
                diagonal = np.bincount(bi, weights=bg, minlength=n)
                rhs = storage * old_t + np.bincount(bi, weights=bg * bt, minlength=n)
                updated = _solve(diags(storage + diagonal) - B @ diags(kf * mesh.area) @ G, rhs)
                if np.min(updated) < 0:
                    raise ArithmeticError("Unstructured heat solve cooled below the no-ice model range.")
                if np.max(np.abs(updated - guess)) < 1e-6:
                    t = updated
                    break
                guess = .5 * (guess + updated)
            else:
                raise ArithmeticError("Unstructured heat iteration failed. Reduce the timestep.")
            heat_total += float(np.dot(bg, bt - t[bi]) * dt)
            beta = R_WATER_VAPOUR * (t + 273.15) / config.porosity
            old_v, guess_v = vapour.copy(), vapour.copy()
            for _ in range(40):
                rho = np.maximum((guess_v[mesh.i] + guess_v[mesh.j]) / (2 * config.porosity), 0)
                conductance = rho * config.intrinsic_permeability_m2 / config.vapour_viscosity_pa_s * mesh.area
                bconductance = np.zeros(len(bi))
                bp = np.zeros(len(bi))
                for tag, history in pressure.items():
                    mask = mesh.tags == tag
                    bp[mask] = history[frame-1] + f * (history[frame] - history[frame-1])
                    density = .5 * (guess_v[bi[mask]] / config.porosity + bp[mask] / (R_WATER_VAPOUR * (t[bi[mask]] + 273.15)))
                    bconductance[mask] = density * config.intrinsic_permeability_m2 / config.vapour_viscosity_pa_s * mesh.boundary_area[mask] / mesh.boundary_distance[mask]
                bd = np.bincount(bi, weights=bconductance * beta[bi], minlength=n)
                rhs = volume / dt * old_v + np.bincount(bi, weights=bconductance * bp, minlength=n)
                updated = _solve(diags(volume / dt + bd) - B @ diags(conductance) @ G @ diags(beta), rhs)
                if np.min(updated) < -1e-12:
                    raise ArithmeticError("Unstructured vapour solve produced negative mass. Improve the mesh or reduce the timestep.")
                updated = np.maximum(updated, 0)
                if np.max(np.abs(updated - guess_v) / np.maximum(1e-12, np.maximum(updated, guess_v))) < 1e-7:
                    vapour = updated
                    break
                guess_v = .5 * (guess_v + updated)
            else:
                raise ArithmeticError("Unstructured vapour iteration failed. Reduce the timestep.")
            water_out += float(np.dot(bconductance, beta[bi] * vapour[bi] - bp) * dt)
            if liquid_solver is not None:
                theta, count = liquid_solver.advance(liquid / 1000, dt)
                liquid = theta * 1000
                liquid_steps += count
                if liquid_steps > 2_000_000:
                    raise ValueError("Unstructured Richards transport exceeded its step limit.")
            previous = liquid.copy()
            t, liquid, vapour = _equilibrate_fields(t, liquid, vapour, config)
            if liquid_solver is not None and np.any(liquid / 1000 > config.porosity + 1e-8):
                raise ArithmeticError("Condensation exceeded pore volume.")
            change = liquid - previous
            evap_mass += np.maximum(-change, 0)
            cond_mass += np.maximum(change, 0)
            steps += 1
            elapsed += dt
        ts[frame], ls[frame], vs[frame] = t, liquid, vapour
        ps[frame] = vapour * R_WATER_VAPOUR * (t + 273.15) / config.porosity
        ev[frame], co[frame] = evap_mass / duration, cond_mass / duration
    final_energy = float(volume @ (_sensible_energy_density(config, t) + config.latent_heat_j_kg * vapour))
    return TetraMoistureResult(times.copy(), ts, ls, vs, ps, ev, co,
                              float(volume @ (liquid + vapour) + water_out - initial_water),
                              final_energy - initial_energy - heat_total + config.latent_heat_j_kg * water_out,
                              steps, liquid_steps)
