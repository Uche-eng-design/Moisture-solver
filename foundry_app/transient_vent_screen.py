"""Screen modelled moisture evaporation against a legacy vent report.

This is an upper-bound demand comparison with an optional quasi-steady
back-pressure estimate, not a coupled cavity-pressure or vent-flow solution.
See the assumptions returned with the result.
"""

from __future__ import annotations

import math

import numpy as np

from .moisture_solver_1d import R_WATER_VAPOUR

P_ATM_PA = 101325.0
R_UNIVERSAL_J_MOLK = 8.314462618


def _rebuild_vent_curve(vent_report: dict):
    """Rebuild the legacy nonlinear vent curve from a complete saved report."""
    from vent_efficiency_checker import DP_CAP, afs_to_perm_m2
    from vent_vision_pipeline import build_conditions

    inputs = vent_report.get("inputs", {})
    groups = vent_report.get("vent_groups", [])
    required = ("L", "W", "Hb", "rho_sand", "V_l", "h_cav", "H_s", "rho_m",
                "T_pour", "T_amb", "t_fill", "m_binder", "comb_pct", "moist_pct",
                "alpha", "M_comb_g", "theta", "P_afs", "psi", "L_perm_mm", "K", "loss")
    if not isinstance(inputs, dict) or not groups or any(key not in inputs for key in required):
        return None, "The saved vent report lacks complete inputs for rebuilding its nonlinear flow curve."

    def number(key, *, optional=False):
        raw = inputs.get(key)
        if optional and (raw is None or not str(raw).strip()):
            return None
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"Vent report input {key!r} is not finite.")
        return value

    try:
        p = {
            "L": number("L") * 1e-3, "W": number("W") * 1e-3, "Hb": number("Hb") * 1e-3,
            "rho_sand": number("rho_sand"), "V_cav": number("V_l") * 1e-3,
            "h_cav": number("h_cav") * 1e-3, "H_s": number("H_s") * 1e-3,
            "rho_m": number("rho_m"), "T_pour": number("T_pour") + 273.15,
            "T_amb": number("T_amb") + 273.15, "t_fill": number("t_fill"),
            "m_binder": number("m_binder"), "comb_pct": number("comb_pct"),
            "moist_pct": number("moist_pct"), "alpha": number("alpha"),
            "M_comb": number("M_comb_g") * 1e-3, "theta": number("theta"),
            "K": number("K"), "loss": number("loss"),
        }
        area_cm2 = number("A_cav_cm2", optional=True)
        p["A_cav"] = area_cm2 * 1e-4 if area_cm2 else 6.0 * p["V_cav"] ** (2.0 / 3.0)
        p["P_afs"] = number("P_afs")
        if p["P_afs"] < 0:
            raise ValueError("Saved AFS permeability cannot be negative.")
        p["perm"] = afs_to_perm_m2(p["P_afs"]) if p["P_afs"] > 0 else 0.0
        p["A_perm"] = 0.0
        p["L_perm"] = 1.0
        if p["perm"] > 0:
            psi = number("psi")
            if not 0 < psi <= 1:
                raise ValueError("Saved exposed cavity fraction is outside (0, 1].")
            p["A_perm"] = p["A_cav"] * psi
            path_mm = number("L_perm_mm", optional=True)
            p["L_perm"] = (path_mm * 1e-3 if path_mm is not None else
                           max((min(p["L"], p["W"], p["Hb"]) - p["V_cav"] ** (1.0 / 3.0)) / 2.0, 0.005))
        p["vents"] = [(int(item["count"]), float(item["diameter_m"]), float(item["height_m"]))
                      for item in groups]
        if any(n < 1 or d <= 0 or h <= 0 for n, d, h in p["vents"]):
            raise ValueError("Saved vent groups contain non-positive dimensions or counts.")
        conditions, _details = build_conditions(p)
        saved = vent_report.get("result", {})
        saved_capacity = float(saved["vent_capacity_m3_s"]) + float(saved["sand_capacity_m3_s"])
        rebuilt_capacity = conditions.total_flow(p["vents"], conditions.dP_all)
        if not math.isfinite(saved_capacity) or abs(rebuilt_capacity - saved_capacity) > max(1e-8, 0.01 * max(saved_capacity, rebuilt_capacity)):
            return None, "Reconstructed vent capacity differs from the saved report by more than 1%; only the fixed-capacity screen is available."
        return (conditions, p["vents"], DP_CAP), ""
    except (ImportError, KeyError, TypeError, ValueError, OverflowError) as exc:
        return None, f"Could not reconstruct the legacy vent pressure curve: {exc}"


def _required_back_pressure(conditions, vents, demand_m3_s: float, pressure_limit_pa: float):
    """Solve the legacy quasi-steady flow curve for a required load."""
    if demand_m3_s <= conditions.total_flow(vents, 0.0):
        return 0.0
    if conditions.total_flow(vents, pressure_limit_pa) < demand_m3_s:
        return None
    low, high = 0.0, pressure_limit_pa
    for _ in range(70):
        middle = 0.5 * (low + high)
        if conditions.total_flow(vents, middle) < demand_m3_s:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def screen_3d_evaporation_against_vent_report(result, vent_report: dict, *, pour_start_s: float):
    """Compare 3D gross evaporation and fill/binder demand to saved capacity.

    Uses the 3D model's interval-average gross evaporation source and each
    sand-cell temperature to estimate ideal-steam volume flow at 1 atm. The
    The legacy report supplies a fixed-capacity comparison and, when its inputs
    are complete, an optional nonlinear quasi-steady pressure curve.
    """
    if not math.isfinite(float(pour_start_s)):
        raise ValueError("Pour start time must be finite and expressed in seconds on the model time axis.")
    if not isinstance(vent_report, dict) or vent_report.get("format") != "vent-efficiency-report":
        raise ValueError("Load a completed vent-efficiency report from this workbench first.")
    data = vent_report.get("result", {})
    inputs = vent_report.get("inputs", {})
    required = ("vent_capacity_m3_s", "sand_capacity_m3_s", "metal_fill_flow_m3_s",
                "binder_gas_mass_estimate_kg", "estimated_vent_gas_temperature_C")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError("The saved vent report lacks: " + ", ".join(missing))
    try:
        fill_s = float(inputs["t_fill"])
        binder_molar_mass = float(inputs["M_comb_g"]) * 1e-3
        temperature_k = float(data["estimated_vent_gas_temperature_C"]) + 273.15
        vent_capacity = float(data["vent_capacity_m3_s"])
        sand_capacity = float(data["sand_capacity_m3_s"])
        metal_fill_flow = float(data["metal_fill_flow_m3_s"])
        binder_mass = float(data["binder_gas_mass_estimate_kg"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("The saved vent report has incomplete or non-numeric flow inputs.") from exc
    values = (fill_s, binder_molar_mass, temperature_k, vent_capacity, sand_capacity,
              metal_fill_flow, binder_mass)
    if any(not math.isfinite(value) for value in values) or fill_s <= 0 or binder_molar_mass <= 0 or temperature_k <= 0:
        raise ValueError("Vent report values must be finite; fill time, gas molar mass, and gas temperature must be positive.")
    if min(vent_capacity, sand_capacity, metal_fill_flow, binder_mass) < 0:
        raise ValueError("Vent report capacities and gas loads cannot be negative.")

    times = np.asarray(result.times_s, dtype=float)
    if times.ndim != 1 or times.size < 2 or not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("The moisture result needs at least two strictly increasing finite output times.")
    if not np.isfinite(result.config.latent_heat_j_kg):
        raise ValueError("Moisture result configuration is invalid.")
    nz, ny, nx = result.grid_shape
    dx = result.lengths_m[0] / nx
    dy = result.lengths_m[1] / ny
    dz = result.lengths_m[2] / nz
    cell_volume = dx * dy * dz
    capacity = vent_capacity + sand_capacity
    rebuilt = _rebuild_vent_curve(vent_report)
    vent_curve = rebuilt[0]
    if vent_curve is not None:
        curve_conditions, curve_vents, pressure_limit = vent_curve
        pressure_curve_error = ""
    else:
        curve_conditions = curve_vents = pressure_limit = None
        pressure_curve_error = rebuilt[1]
    binder_flow = (binder_mass / binder_molar_mass) * R_UNIVERSAL_J_MOLK * temperature_k / P_ATM_PA / fill_s
    pour_end_s = float(pour_start_s) + fill_s
    rows = []
    for frame in range(1, times.size):
        start_s, end_s = float(times[frame - 1]), float(times[frame])
        interval_s = end_s - start_s
        overlap_s = max(0.0, min(end_s, pour_end_s) - max(start_s, float(pour_start_s)))
        fill_fraction = overlap_s / interval_s
        rate = np.asarray(result.evaporation_kg_m3_s[frame], dtype=float)
        temp_k = np.asarray(result.temperature_c[frame], dtype=float) + 273.15
        mask = result.sand_mask
        if rate.shape != (nz, ny, nx) or temp_k.shape != (nz, ny, nx):
            raise ValueError("Moisture result field dimensions do not match its grid metadata.")
        gross_steam_kg_s = float(np.sum(rate[mask]) * cell_volume)
        steam_volume_flow = float(np.sum(
            rate[mask] * (R_WATER_VAPOUR * temp_k[mask] / P_ATM_PA)
        ) * cell_volume)
        cavity_exchange_kg_s = (float(result.cavity_exchange_rate_kg_s[frame])
                                if getattr(result, "cavity_pressure_history_pa", None) is not None else None)
        cavity_exchange_volume_m3_s = (cavity_exchange_kg_s * R_WATER_VAPOUR * temperature_k / P_ATM_PA
                                       if cavity_exchange_kg_s is not None else None)
        metal_flow = metal_fill_flow * fill_fraction
        binder_flow_interval = binder_flow * fill_fraction
        total_demand = metal_flow + binder_flow_interval + steam_volume_flow
        ratio = None if total_demand <= 0 else min(1.0, capacity / total_demand)
        required_pressure = (_required_back_pressure(curve_conditions, curve_vents, total_demand, pressure_limit)
                             if curve_conditions is not None and total_demand > 0 else None)
        pressure_capacity = (curve_conditions.total_flow(curve_vents, curve_conditions.dP_all)
                             if curve_conditions is not None else None)
        pressure_curve_fraction = (None if pressure_capacity is None or total_demand <= 0
                                  else min(1.0, pressure_capacity / total_demand))
        fixed_capacity_ratio = None if total_demand <= 0 else capacity / total_demand
        pressure_capacity_ratio = (None if pressure_capacity is None or total_demand <= 0
                                   else pressure_capacity / total_demand)
        rows.append({
            "interval_start_s": start_s,
            "interval_end_s": end_s,
            "interval_duration_s": interval_s,
            "pour_overlap_s": overlap_s,
            "gross_evaporation_kg_s": gross_steam_kg_s,
            "ideal_steam_volume_flow_m3_s": steam_volume_flow,
            "net_sand_to_cavity_transfer_kg_s": cavity_exchange_kg_s,
            "net_sand_to_cavity_ideal_gas_flow_m3_s_at_report_temperature_and_1atm": cavity_exchange_volume_m3_s,
            "metal_fill_demand_m3_s": metal_flow,
            "binder_gas_demand_m3_s": binder_flow_interval,
            "total_screened_demand_m3_s": total_demand,
            "fixed_capacity_at_report_allowable_pressure_m3_s": capacity,
            "screened_capacity_fraction": ratio,
            "fixed_capacity_to_demand_ratio": fixed_capacity_ratio,
            "fixed_capacity_deficit_m3_s": max(0.0, total_demand - capacity),
            "quasi_steady_required_back_pressure_pa": required_pressure,
            "allowable_back_pressure_pa": curve_conditions.dP_all if curve_conditions is not None else None,
            "quasi_steady_pressure_margin": (None if required_pressure in (None, 0.0) or curve_conditions is None
                                              else curve_conditions.dP_all / required_pressure),
            "quasi_steady_capacity_fraction_at_allowable": pressure_curve_fraction,
            "quasi_steady_capacity_to_demand_ratio_at_allowable": pressure_capacity_ratio,
            "quasi_steady_capacity_deficit_at_allowable_m3_s": (
                None if pressure_capacity is None else max(0.0, total_demand - pressure_capacity)),
            "pressure_curve_exceeds_model_limit": (
                None if curve_conditions is None or total_demand <= 0 else required_pressure is None),
        })
    positive = [row for row in rows if row["total_screened_demand_m3_s"] > 0]
    worst = min(positive, key=lambda row: row["screened_capacity_fraction"]) if positive else None
    metadata = {
        "method": "one-way transient demand screen with optional quasi-steady pressure back-calculation",
        "prescribed_cavity_pressure_boundary_applied": getattr(result, "cavity_pressure_history_pa", None) is not None,
        "cavity_exchange_history_used_for_capacity_screen": False,
        "pour_start_s": float(pour_start_s),
        "pour_end_s": pour_end_s,
        "vent_report_app_version": vent_report.get("app_version"),
        "vent_groups": vent_report.get("vent_groups", []),
        "vent_report_inputs": inputs,
        "vent_report_capacity_components_m3_s": {
            "vents": vent_capacity,
            "porous_sand": sand_capacity,
        },
        "base_demand_parameters": {
            "metal_fill_flow_m3_s": metal_fill_flow,
            "binder_gas_mass_kg": binder_mass,
            "binder_molar_mass_kg_mol": binder_molar_mass,
            "binder_flow_during_fill_m3_s": binder_flow,
            "assumed_vent_gas_temperature_C": temperature_k - 273.15,
            "fill_time_s": fill_s,
        },
        "vent_report_capacity_m3_s": capacity,
        "moisture_model_version": "experimental structured-grid moisture solver",
        "fixed_capacity_fraction_minimum": worst["screened_capacity_fraction"] if worst else None,
        "minimum_fixed_capacity_to_demand_ratio": min(
            (row["fixed_capacity_to_demand_ratio"] for row in positive), default=None),
        "maximum_fixed_capacity_deficit_m3_s": max(
            (row["fixed_capacity_deficit_m3_s"] for row in rows), default=None),
        "quasi_steady_pressure_curve_status": pressure_curve_error or "rebuilt from saved vent inputs; fixed mixture properties and legacy incompressible vent equations",
        "maximum_quasi_steady_required_back_pressure_pa": max(
            (row["quasi_steady_required_back_pressure_pa"] for row in rows
             if row["quasi_steady_required_back_pressure_pa"] is not None), default=None),
        "quasi_steady_intervals_above_model_limit": sum(
            row["total_screened_demand_m3_s"] > 0 and
            row["quasi_steady_required_back_pressure_pa"] is None
            for row in rows) if curve_conditions is not None else 0,
        "minimum_quasi_steady_capacity_to_demand_ratio_at_allowable": min(
            (row["quasi_steady_capacity_to_demand_ratio_at_allowable"] for row in rows
             if row["quasi_steady_capacity_to_demand_ratio_at_allowable"] is not None), default=None),
        "maximum_quasi_steady_capacity_deficit_at_allowable_m3_s": max(
            (row["quasi_steady_capacity_deficit_at_allowable_m3_s"] for row in rows
             if row["quasi_steady_capacity_deficit_at_allowable_m3_s"] is not None), default=None),
        "quasi_steady_pressure_model_limit_pa": pressure_limit,
        "peak_gross_evaporation_kg_s": max(row["gross_evaporation_kg_s"] for row in rows),
        "limitations": [
            "Treats all gross sand evaporation as immediate steam demand, even if the 3D model later condenses or stores that water; this is an upper-bound screening assumption.",
            "If a prescribed cavity-pressure history was supplied, signed Darcy sand/cavity exchange is reported separately in each row but is not used by this capacity comparison. Without that history, cavity walls are gas-tight in the moisture run.",
            "Vent plus sand capacity is held fixed at the allowable pressure and gas properties of the saved vent report; mixture density and pressure are not recalculated as steam demand changes.",
            "Optional required-back-pressure values solve the legacy nonlinear vent curve per interval, but are quasi-steady algebraic estimates. They include no cavity gas storage/compressibility or feedback from cavity pressure into sand moisture transport.",
            "Metal filling and binder gas generation are distributed uniformly over the user-specified fill interval, matching the legacy average-load assumption.",
            "This is not a transient cavity-pressure prediction or a validated vent-efficiency result.",
        ],
    }
    return rows, metadata
