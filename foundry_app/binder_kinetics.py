"""User-calibrated apparent first-order binder gas-release kinetics.

This module computes time-resolved source terms from measured/fitted kinetic
parameters. It supplies no universal binder constants and does not itself solve
gas pressure, species transport, or binder reaction heat.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np


R_UNIVERSAL_J_MOLK = 8.31446261815324


@dataclass(frozen=True)
class BinderReaction:
    """One apparent first-order mass-loss reaction and its gas yield."""

    name: str
    pre_exponential_s: float
    activation_energy_j_mol: float
    gas_yield_kg_per_kg_binder: float
    gas_molar_mass_kg_mol: float

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("Each binder reaction needs a name.")
        values = (self.pre_exponential_s, self.activation_energy_j_mol,
                  self.gas_yield_kg_per_kg_binder, self.gas_molar_mass_kg_mol)
        if any(not math.isfinite(v) for v in values):
            raise ValueError(f"Binder reaction {self.name!r} has a non-finite parameter.")
        if self.pre_exponential_s <= 0 or self.activation_energy_j_mol <= 0:
            raise ValueError(f"Binder reaction {self.name!r} needs positive Arrhenius parameters.")
        if not 0 <= self.gas_yield_kg_per_kg_binder <= 1:
            raise ValueError(f"Binder reaction {self.name!r} gas yield must be from 0 to 1 kg/kg.")
        if self.gas_molar_mass_kg_mol <= 0:
            raise ValueError(f"Binder reaction {self.name!r} molar mass must be positive.")


@dataclass(frozen=True)
class BinderKineticsConfig:
    binder_mass_by_cell_kg: tuple[float, ...]
    reactions: tuple[BinderReaction, ...]
    max_internal_step_s: float = 0.05
    max_internal_steps: int = 2_000_000

    def validate(self) -> None:
        if not self.binder_mass_by_cell_kg or any(
                not math.isfinite(v) or v < 0 for v in self.binder_mass_by_cell_kg):
            raise ValueError("Binder mass by cell must be a non-empty sequence of finite non-negative kg values.")
        if not self.reactions:
            raise ValueError("Provide at least one measured or fitted apparent binder reaction.")
        names = [reaction.name.strip() for reaction in self.reactions]
        if len(set(names)) != len(names):
            raise ValueError("Binder reaction names must be unique.")
        for reaction in self.reactions:
            reaction.validate()
        total_yield = sum(item.gas_yield_kg_per_kg_binder for item in self.reactions)
        if total_yield > 1.0 + 1e-12:
            raise ValueError("Total gas yield across parallel reactions cannot exceed 1 kg gas per kg initial binder.")
        if not math.isfinite(self.max_internal_step_s) or self.max_internal_step_s <= 0:
            raise ValueError("Binder kinetics maximum step must be finite and positive.")
        if not isinstance(self.max_internal_steps, int) or self.max_internal_steps < 1:
            raise ValueError("Binder kinetics internal-step limit must be a positive integer.")


@dataclass(frozen=True)
class BinderKineticsResult:
    times_s: np.ndarray
    reaction_names: tuple[str, ...]
    gas_molar_masses_kg_mol: np.ndarray
    gas_mass_rate_kg_s_by_reaction_cell: np.ndarray  # time interval, reaction, cell
    cumulative_gas_mass_kg_by_reaction: np.ndarray  # time, reaction
    final_conversion_by_reaction_cell: np.ndarray  # reaction, cell
    internal_steps: int
    config: BinderKineticsConfig

    @property
    def total_gas_rate_kg_s(self) -> np.ndarray:
        return np.sum(self.gas_mass_rate_kg_s_by_reaction_cell, axis=(1, 2))


def simulate_binder_release(
    times_s: Sequence[float],
    temperature_history_c: np.ndarray,
    config: BinderKineticsConfig,
) -> BinderKineticsResult:
    """Integrate parallel first-order reactions along supplied local histories.

    `temperature_history_c` has shape (time, cell), with binder mass specified
    for each cell. Temperatures are linearly interpolated over every output
    interval and Arrhenius conversion is integrated over bounded substeps.
    Returned rates are interval averages, not instantaneous frame values.
    The reaction parameters and gas yields must be fitted from the actual
    binder recipe and supported by thermal-analysis/evolved-gas measurements.
    """
    config.validate()
    times = np.asarray(times_s, dtype=float)
    temperatures = np.asarray(temperature_history_c, dtype=float)
    cells = len(config.binder_mass_by_cell_kg)
    if times.ndim != 1 or len(times) < 2 or np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Binder temperature times must be finite and strictly increasing with at least two samples.")
    if temperatures.shape != (times.size, cells) or np.any(~np.isfinite(temperatures)):
        raise ValueError(f"Binder temperature history must have finite shape ({times.size}, {cells}).")
    if np.any(temperatures < 0):
        raise ValueError("Binder kinetics currently requires temperatures at or above 0 °C.")

    binder_mass = np.asarray(config.binder_mass_by_cell_kg, dtype=float)
    reactions = config.reactions
    conversion = np.zeros((len(reactions), cells), dtype=float)
    interval_rates = np.zeros((times.size - 1, len(reactions), cells), dtype=float)
    cumulative = np.zeros((times.size, len(reactions)), dtype=float)
    total_steps = 0

    for frame, interval in enumerate(np.diff(times)):
        nsteps = max(1, math.ceil(float(interval) / config.max_internal_step_s))
        total_steps += nsteps
        if total_steps > config.max_internal_steps:
            raise ValueError(f"Binder release needs more than {config.max_internal_steps:,} internal steps; increase the maximum step or reduce the history duration.")
        dt = float(interval) / nsteps
        released = np.zeros(len(reactions), dtype=float)
        for step in range(nsteps):
            fraction = (step + 0.5) / nsteps
            temp_k = (temperatures[frame] + fraction * (temperatures[frame + 1] - temperatures[frame])) + 273.15
            for reaction_index, reaction in enumerate(reactions):
                rate_constant = reaction.pre_exponential_s * np.exp(
                    -reaction.activation_energy_j_mol / (R_UNIVERSAL_J_MOLK * temp_k))
                old_conversion = conversion[reaction_index]
                # Exact update for first-order d(alpha)/dt=k(T)(1-alpha).
                new_conversion = 1.0 - (1.0 - old_conversion) * np.exp(-rate_constant * dt)
                delta = np.maximum(0.0, new_conversion - old_conversion)
                conversion[reaction_index] = new_conversion
                released[reaction_index] += float(np.sum(
                    binder_mass * reaction.gas_yield_kg_per_kg_binder * delta))
                interval_rates[frame, reaction_index] += (
                    binder_mass * reaction.gas_yield_kg_per_kg_binder * delta / float(interval))
        cumulative[frame + 1] = cumulative[frame] + released

    return BinderKineticsResult(
        times_s=times,
        reaction_names=tuple(item.name for item in reactions),
        gas_molar_masses_kg_mol=np.asarray([item.gas_molar_mass_kg_mol for item in reactions]),
        gas_mass_rate_kg_s_by_reaction_cell=interval_rates,
        cumulative_gas_mass_kg_by_reaction=cumulative,
        final_conversion_by_reaction_cell=conversion,
        internal_steps=total_steps,
        config=config,
    )
