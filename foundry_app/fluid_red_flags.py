"""Transparent fluid-dynamics checks; these flag review needs, not defects."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence


@dataclass(frozen=True)
class RedFlag:
    code: str
    severity: str
    message: str
    value: float | None = None
    threshold: float | None = None


def assess_fluid_results(
    *,
    mach_numbers: Sequence[float] = (),
    reynolds_numbers: Sequence[float] = (),
    mass_imbalance_fraction: float | None = None,
    max_courant_number: float | None = None,
    pressure_pa: Sequence[float] = (),
    pressure_reference_pa: float = 101325.0,
    forchheimer_to_darcy_ratio: float | None = None,
    free_surface_fill: bool = False,
) -> list[RedFlag]:
    """Return simple diagnostics based on supplied solver outputs.

    Thresholds are explicitly engineering screening values. They are not
    universal acceptance criteria and should be configured for the chosen case.
    """
    def checked_values(name: str, values: Sequence[float], *, allow_negative: bool = False) -> list[float]:
        checked = []
        for value in values:
            if isinstance(value, bool):
                raise ValueError(f"{name} values must be numeric, not booleans.")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{name} values must be finite numbers.") from exc
            if not math.isfinite(number) or (not allow_negative and number < 0):
                qualifier = "finite" if allow_negative else "finite and non-negative"
                raise ValueError(f"{name} values must be {qualifier}.")
            checked.append(number)
        return checked

    mach_numbers = checked_values("Mach number", mach_numbers)
    reynolds_numbers = checked_values("Reynolds number", reynolds_numbers)
    pressure_pa = checked_values("Absolute pressure", pressure_pa)
    for name, value, nonnegative in (
        ("Mass imbalance fraction", mass_imbalance_fraction, False),
        ("Maximum Courant number", max_courant_number, True),
        ("Reference pressure", pressure_reference_pa, True),
        ("Forchheimer-to-Darcy ratio", forchheimer_to_darcy_ratio, True),
    ):
        if value is None:
            continue
        if isinstance(value, bool) or not math.isfinite(float(value)) or (nonnegative and float(value) < 0):
            raise ValueError(f"{name} must be a finite {'non-negative ' if nonnegative else ''}number.")
    if pressure_reference_pa <= 0:
        raise ValueError("Reference pressure must be greater than zero.")
    if not isinstance(free_surface_fill, bool):
        raise ValueError("free_surface_fill must be a JSON boolean.")
    flags: list[RedFlag] = []
    if mach_numbers:
        peak = max(abs(value) for value in mach_numbers)
        if peak >= 0.3:
            flags.append(RedFlag("compressibility", "warning", "Peak Mach number is at or above 0.3; review compressibility and density variation.", peak, 0.3))
    if reynolds_numbers:
        peak = max(reynolds_numbers)
        if peak > 2300:
            flags.append(RedFlag("flow_regime", "review", "At least one passage is above the nominal laminar-pipe transition range; do not rely on laminar friction assumptions.", peak, 2300))
    if mass_imbalance_fraction is not None and abs(mass_imbalance_fraction) > 0.01:
        flags.append(RedFlag("mass_closure", "warning", "Global mass imbalance exceeds 1%; check convergence, open boundaries, and report integration.", mass_imbalance_fraction, 0.01))
    if max_courant_number is not None and max_courant_number > 1.0:
        flags.append(RedFlag("time_resolution", "warning", "Maximum Courant number exceeds 1; assess transient time-step sensitivity and solver scheme limits.", max_courant_number, 1.0))
    if pressure_pa:
        if any(not math.isfinite(p) for p in pressure_pa):
            flags.append(RedFlag("nonfinite_pressure", "error", "Pressure field contains non-finite values."))
        peak_gauge = max(abs(p - pressure_reference_pa) for p in pressure_pa)
        if peak_gauge > 0.1 * pressure_reference_pa:
            flags.append(RedFlag("large_pressure_ratio", "review", "Gauge pressure exceeds 10% of the reference pressure; check low-Mach/incompressible assumptions.", peak_gauge, 0.1 * pressure_reference_pa))
    if forchheimer_to_darcy_ratio is not None and forchheimer_to_darcy_ratio > 0.1:
        flags.append(RedFlag("porous_inertia", "review", "Estimated inertial porous-flow contribution exceeds 10% of Darcy drag; consider a Darcy–Forchheimer model.", forchheimer_to_darcy_ratio, 0.1))
    if free_surface_fill:
        flags.append(RedFlag("free_surface", "review", "Free-surface filling is in scope; check air entrainment, oxide-film folding, jet impingement, and whether the selected model resolves them."))
    if not flags:
        flags.append(RedFlag("no_triggered_check", "info", "No supplied metric crossed these screening thresholds. Missing metrics remain unassessed."))
    return flags
