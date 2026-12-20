#!/usr/bin/env python3
"""
Gas evacuation efficiency of an EXISTING vent (flow-off) design.

Companion to flowoff_calculator.py, which sizes new vents. Here the vents are
known (number, diameter, height, possibly several different types) and the
script reports how well they evacuate the cavity gas.

Model (quasi-steady, incompressible vent flow, common cavity pressure dP):

    Q_req = Q_m + Q_g                      gas to evacuate (m3/s, at gas temp)
    Q_p   = k * A * dP / (mu * L)          escape through the sand (Darcy)
    per vent:  dP + (rho_a - rho_g) g H = 0.5 rho_g v^2 (K + f H/d)
    Q(dP)  = sum(n_i * pi d_i^2/4 * v_i) + Q_p

    eta        = min(1, Q(dP_allow) / Q_req)       evacuation efficiency
    dP_req     : cavity back-pressure at which Q(dP) = Q_req
    margin     = dP_allow / dP_req

Run:  python vent_efficiency_checker.py
All prompts show units. Press Enter to accept a [default].
"""

import math
import sys

# ----------------------------------------------------------------- constants
R_GAS = 8.314462618      # J/(mol K)
M_AIR = 0.02897          # kg/mol
M_STEAM = 0.018016       # kg/mol
P_ATM = 101325.0         # Pa
G = 9.80665              # m/s^2
GAMMA = 1.4
DP_CAP = 0.3 * P_ATM     # beyond this the incompressible model is meaningless


# ------------------------------------------------------------------- input
def ask(prompt, default=None, minimum=None, maximum=None,
        strictly_positive=False, integer=False):
    """Prompt for a number. Blank returns default (if any)."""
    suffix = f" [{default}]" if default is not None else ""
    while True:
        raw = input(f"{prompt}{suffix}: ").strip()
        if raw == "":
            if default is not None:
                return default
            print("  A value is required.")
            continue
        try:
            val = int(raw) if integer else float(raw)
        except ValueError:
            print("  Please enter a number.")
            continue
        if strictly_positive and val <= 0:
            print("  Value must be greater than zero.")
            continue
        if minimum is not None and val < minimum:
            print(f"  Value must be at least {minimum}.")
            continue
        if maximum is not None and val > maximum:
            print(f"  Value must be at most {maximum}.")
            continue
        return val


def ask_optional(prompt):
    """Prompt for a number; blank returns None."""
    while True:
        raw = input(f"{prompt} (Enter to skip): ").strip()
        if raw == "":
            return None
        try:
            val = float(raw)
        except ValueError:
            print("  Please enter a number.")
            continue
        if val <= 0:
            print("  Value must be greater than zero.")
            continue
        return val


# ----------------------------------------------------------------- physics
def air_viscosity(T):
    """Sutherland's law for air, Pa s."""
    return 1.458e-6 * T ** 1.5 / (T + 110.4)


def friction_factor(Re):
    """Darcy friction factor for a smooth duct."""
    if Re <= 0:
        return 0.0
    if Re < 2300:
        return 64.0 / Re                      # laminar
    if Re <= 1e5:
        return 0.316 * Re ** -0.25            # Blasius
    return 0.184 * Re ** -0.2                 # smooth-pipe, higher Re


def afs_to_perm_m2(P_afs):
    """Convert an AFS permeability number to intrinsic permeability (m2).

    AFS definition: Q[cm3/min] = P_afs * A[cm2] * p[gf/cm2] / h[cm].
    Darcy: Q/A = (k/mu) * dP/L. Equating the two (air at 20 C):
        k = P_afs * mu * (1 cm/min) / (1 gf/cm2 per cm)
    """
    v_unit = 0.01 / 60.0
    grad_unit = 98.0665 / 0.01
    return P_afs * air_viscosity(293.15) * v_unit / grad_unit


class Conditions:
    """Gas load, gas properties and sand escape path for one casting."""

    def __init__(self, V_cav, t_fill, m_gas, M_gen, T_gas, T_amb, K, dP_all,
                 perm=0.0, A_perm=0.0, L_perm=1.0):
        self.K = K
        self.dP_all = dP_all
        self.T_gas = T_gas
        self.m_gas = m_gas

        n_air = P_ATM * V_cav / (R_GAS * T_amb)
        n_gen = m_gas / M_gen
        self.M_mix = (n_air * M_AIR + n_gen * M_gen) / (n_air + n_gen)

        self.rho_g = P_ATM * self.M_mix / (R_GAS * T_gas)
        self.rho_a = P_ATM * M_AIR / (R_GAS * T_amb)
        self.mu = air_viscosity(T_gas)
        self.a_sound = math.sqrt(GAMMA * R_GAS * T_gas / self.M_mix)

        self.Q_m = V_cav / t_fill
        self.Q_g = n_gen * R_GAS * T_gas / P_ATM / t_fill
        self.Q_req = self.Q_m + self.Q_g

        # Sand escape conductance, m3/s per Pa
        self.Cp = perm * A_perm / (self.mu * L_perm) if perm > 0 else 0.0

    def vent_velocity(self, d, H, dP):
        """Mean gas velocity (m/s) in one vent at cavity back-pressure dP."""
        drive = dP + (self.rho_a - self.rho_g) * G * H
        if drive <= 0:
            return 0.0

        def resid(v):
            if v <= 0:
                return -drive
            f = friction_factor(self.rho_g * v * d / self.mu)
            return 0.5 * self.rho_g * v * v * (self.K + f * H / d) - drive

        lo, hi = 0.0, 1.0
        while resid(hi) < 0 and hi < 1e4:
            hi *= 2.0
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            if resid(mid) < 0:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def vent_flow(self, vents, dP, scale=1.0):
        """Total vent flow (m3/s); vents = [(n, d, H), ...]."""
        total = 0.0
        for n, d, H in vents:
            ds = d * scale
            total += n * math.pi * ds ** 2 / 4.0 * self.vent_velocity(ds, H, dP)
        return total

    def total_flow(self, vents, dP, scale=1.0):
        return self.vent_flow(vents, dP, scale) + self.Cp * dP

    def efficiency(self, vents, scale=1.0):
        return min(1.0, self.total_flow(vents, self.dP_all, scale) / self.Q_req)

    def required_dP(self, vents):
        """Back-pressure (Pa) at which the design just passes all the gas.

        Returns 0.0 if no overpressure is needed, None if it exceeds DP_CAP.
        """
        if self.total_flow(vents, 0.0) >= self.Q_req:
            return 0.0
        lo, hi = 0.0, max(self.dP_all, 100.0)
        while self.total_flow(vents, hi) < self.Q_req:
            hi *= 2.0
            if hi > DP_CAP:
                return None
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            if self.total_flow(vents, mid) < self.Q_req:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def diameter_scale_for_full(self, vents, s_max=10.0):
        """Smallest factor on ALL vent diameters giving eta = 1 (None if > s_max)."""
        if self.efficiency(vents) >= 1.0:
            return 1.0
        if self.efficiency(vents, s_max) < 1.0:
            return None
        lo, hi = 1.0, s_max
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if self.efficiency(vents, mid) < 1.0:
                lo = mid
            else:
                hi = mid
        return hi


# -------------------------------------------------------------------- main
def main():
    print("=" * 66)
    print(" EVACUATION EFFICIENCY OF AN EXISTING VENT DESIGN")
    print("=" * 66)

    print("\n-- Mould and casting data --")
    L = ask("Mould box length (mm)", strictly_positive=True) * 1e-3
    W = ask("Mould box width (mm)", strictly_positive=True) * 1e-3
    Hb = ask("Mould box height (mm)", strictly_positive=True) * 1e-3
    rho_sand = ask("Sand bulk density in the mould (kg/m3)", strictly_positive=True)
    V_cav = ask("Cavity volume (litres; 1 L = 1000 cm3)", strictly_positive=True) * 1e-3
    h_cav = ask("Vertical height of the cavity itself (mm)", strictly_positive=True) * 1e-3
    H_s = ask("Height from top of basin to bottom of cavity (mm)",
              strictly_positive=True) * 1e-3
    rho_m = ask("Molten metal density (kg/m3)", strictly_positive=True)
    T_pour = ask("Pouring temperature (deg C)", minimum=100.0) + 273.15
    T_amb = ask("Ambient temperature (deg C)", minimum=-40.0) + 273.15
    t_fill = ask("Pour / fill time (s)", strictly_positive=True)

    V_box = L * W * Hb
    if V_cav >= V_box:
        print("\nCavity volume is not smaller than the mould box volume. "
              "Check the dimensions.")
        sys.exit(1)
    if H_s <= h_cav:
        print("\nBasin top must be higher than the top of the cavity "
              "(basin-to-cavity-bottom height must exceed the cavity height); "
              "otherwise there is no metallostatic head at the end of fill.")
        sys.exit(1)

    print("\n-- Gas sources --")
    m_binder = ask("Total mass of binder added to the sand (kg)", minimum=0.0)
    comb_pct = ask("Combustible content of the binder (% of binder mass)",
                   minimum=0.0, maximum=100.0)
    moist_pct = ask("Moisture content of the sand (% of sand mass)", minimum=0.0)
    A_in = ask_optional("Cavity surface area in contact with sand (cm2); "
                        "skip to estimate from volume")
    A_cav = A_in * 1e-4 if A_in is not None else 6.0 * V_cav ** (2.0 / 3.0)
    alpha = ask("Sand thermal diffusivity (m2/s) [assumption]", default=5e-7,
                strictly_positive=True)
    M_comb = ask("Mean molar mass of binder combustion gas (g/mol) [assumption]",
                 default=28.0, strictly_positive=True) * 1e-3
    theta = ask("Vent-gas temperature as a fraction of (pour - ambient) rise "
                "[assumption]", default=0.3, strictly_positive=True, maximum=1.0)

    # Heated skin of sand (thickness 2*sqrt(alpha*t)) around the cavity surface
    m_sand = (V_box - V_cav) * rho_sand
    delta = 2.0 * math.sqrt(alpha * t_fill)
    m_heated = min(m_sand, rho_sand * A_cav * delta)
    phi = m_heated / m_sand
    m_moist = m_heated * moist_pct / 100.0
    m_comb = m_binder * phi * comb_pct / 100.0
    m_gas = m_moist + m_comb
    n_gen = m_moist / M_STEAM + m_comb / M_comb
    M_gen = m_gas / n_gen if n_gen > 0 else 0.025
    T_gas = T_amb + theta * (T_pour - T_amb)

    print("\n-- Mould permeability --")
    P_afs = ask("Sand permeability number (AFS; 0 to ignore the sand escape path)",
                default=0.0, minimum=0.0)
    perm = afs_to_perm_m2(P_afs) if P_afs > 0 else 0.0
    A_perm = 0.0
    L_perm = 1.0
    if perm > 0:
        L_in = ask_optional("Typical sand thickness from cavity to outside of mould "
                            "(mm); skip to estimate (cavity assumed centred in box)")
        if L_in is not None:
            L_perm = L_in * 1e-3
        else:
            a_cav = V_cav ** (1.0 / 3.0)
            L_perm = max((min(L, W, Hb) - a_cav) / 2.0, 0.005)
        psi = ask("Average fraction of cavity surface still exposed to sand during "
                  "the fill (0-1) [assumption]", default=0.5,
                  strictly_positive=True, maximum=1.0)
        A_perm = psi * A_cav

    print("\n-- Existing vent design --")
    n_groups = ask("Number of different vent types (groups of identical vents)",
                   default=1, minimum=1, integer=True)
    vents = []
    for i in range(1, n_groups + 1):
        print(f"  Vent type {i}:")
        n = ask("    Number of vents of this type", minimum=1, integer=True)
        d = ask("    Diameter (mm)", strictly_positive=True) * 1e-3
        Hv = ask("    Height above the cavity (mm)", strictly_positive=True) * 1e-3
        vents.append((n, d, Hv))
    K = ask("Entrance + exit loss coefficient K", default=1.5, minimum=0.0)

    print("\n-- Allowable back-pressure --")
    loss = ask("Gating-system pressure loss (Pa; 0 if unknown, which is optimistic)",
               default=0.0, minimum=0.0)
    head_eff = H_s - h_cav
    dP_all = rho_m * G * head_eff - loss
    print(f"  -> cavity height {h_cav * 1000:.0f} mm; gating height (basin top to "
          f"cavity top) {head_eff * 1000:.0f} mm")
    print(f"  -> dP_allow = rho_m*g*gating height - loss = {dP_all:,.0f} Pa")
    if dP_all <= 0:
        print("\nAllowable back-pressure is zero or negative: the gating loss "
              "consumes all the head. No vent design can evacuate gas under these "
              "conditions.")
        sys.exit(1)

    c = Conditions(V_cav, t_fill, m_gas, M_gen, T_gas, T_amb, K, dP_all,
                   perm, A_perm, L_perm)

    # ------------------------------------------------------------- results
    eta = c.efficiency(vents)
    dP_req = c.required_dP(vents)
    n_total = sum(n for n, _, _ in vents)

    print("\n" + "=" * 66)
    print(" RESULTS")
    print("=" * 66)
    print(f" Metal fill rate Q_m            : {c.Q_m:.3e} m3/s")
    print(f" Gas generation rate Q_g        : {c.Q_g:.3e} m3/s")
    print(f" Total gas flow to evacuate     : {c.Q_req:.3e} m3/s")
    print(f" Gas mass evolved (steam+binder): {m_moist:.4g} + {m_comb:.4g} = "
          f"{m_gas:.4g} kg")
    print(f" Vent-gas temperature           : {c.T_gas - 273.15:.0f} deg C")
    print(f" Gas density / viscosity        : {c.rho_g:.3f} kg/m3 / {c.mu:.2e} Pa s")
    print(f" Allowable back-pressure        : {dP_all:,.0f} Pa")

    vent_cap = c.vent_flow(vents, dP_all)
    sand_cap = c.Cp * dP_all
    print(f"\n Capacity at allowable back-pressure ({dP_all:,.0f} Pa):")
    print(f"   Through {n_total} vent(s)            : {vent_cap:.3e} m3/s")
    print(f"   Through the sand               : {sand_cap:.3e} m3/s")
    print(f"   Total capacity                 : {vent_cap + sand_cap:.3e} m3/s")

    print("\n " + "*" * 62)
    print(f" EVACUATION EFFICIENCY  eta = {eta * 100:.1f} %")
    if eta >= 1.0:
        print(" VERDICT: PASS - the design passes all the gas within the allowable "
              "back-pressure.")
    else:
        print(f" VERDICT: FAIL - {100 * (1 - eta):.1f} % of the gas cannot leave; "
              "cavity pressure would exceed the allowable value, risking gas being "
              "forced into the metal (blows, entrapment).")
    print(" " + "*" * 62)

    if dP_req is None:
        print(f"\n Back-pressure needed to pass all the gas: more than "
              f"{DP_CAP:,.0f} Pa (model limit)")
        dP_op = dP_all
    elif dP_req == 0.0:
        print("\n Back-pressure needed to pass all the gas: ~0 Pa (no overpressure)")
        dP_op = 0.0
    else:
        print(f"\n Back-pressure needed to pass all the gas: {dP_req:,.0f} Pa  "
              f"({dP_req / dP_all * 100:.0f} % of allowable)")
        print(f" Safety margin (dP_allow / dP_needed)    : {dP_all / dP_req:.2f}")
        dP_op = min(dP_req, dP_all)

    # ---- per-type breakdown at the operating pressure
    total_op = c.total_flow(vents, dP_op)
    print(f"\n Vent breakdown at the operating back-pressure ({dP_op:,.0f} Pa):")
    print("   Type |  n | d (mm) | H (mm) | v (m/s) | Mach | flow (m3/s) | share")
    print("   -----+----+--------+--------+---------+------+-------------+------")
    max_mach = 0.0
    for i, (n, d, Hv) in enumerate(vents, 1):
        v = c.vent_velocity(d, Hv, dP_op)
        mach = v / c.a_sound
        max_mach = max(max_mach, mach)
        q = n * math.pi * d ** 2 / 4.0 * v
        share = q / total_op * 100 if total_op > 0 else 0.0
        print(f"   {i:4d} | {n:2d} | {d * 1000:6.1f} | {Hv * 1000:6.0f} | {v:7.1f} "
              f"| {mach:4.2f} | {q:11.3e} | {share:4.0f} %")
    if c.Cp > 0:
        q = c.Cp * dP_op
        share = q / total_op * 100 if total_op > 0 else 0.0
        print(f"   sand |    |        |        |         |      | {q:11.3e} "
              f"| {share:4.0f} %")

    # ---- what to do if it fails
    if eta < 1.0:
        s = c.diameter_scale_for_full(vents)
        print("\n To reach 100 % efficiency by enlarging every vent diameter:")
        if s is None:
            print("   Even x10 diameters is not enough. Add vents, lengthen the fill "
                  "time, or reduce the gas load.")
        else:
            sizes = ", ".join(f"{d * s * 1000:.1f}" for _, d, _ in vents)
            print(f"   Scale all diameters by x{s:.2f}  ->  new diameters (mm): {sizes}")

    # ---- validity warnings
    warnings = []
    if any(h_cav + Hv > H_s for _, _, Hv in vents):
        warnings.append("A vent top is above the basin level: metal can only rise to "
                        "basin level, so that vent will not fill completely.")
    if max_mach > 0.3:
        warnings.append("Vent Mach number > 0.3: incompressible model is invalid; "
                        "check for choking at the vent exit.")
    if dP_all > 0.1 * P_ATM:
        warnings.append("dP_allow exceeds 10 % of atmospheric pressure: "
                        "incompressible assumption is marginal.")
    if m_gas == 0:
        warnings.append("Gas generation is zero; real moulds evolve gas, so this "
                        "result is optimistic.")
    warnings.append("Gas mass uses a heated-skin estimate (cavity area x "
                    "2*sqrt(alpha*t)); it is the least certain input. Compare with "
                    "measured gas evolution or simulation.")
    if perm <= 0:
        warnings.append("Mould permeability was ignored (conservative).")
    else:
        warnings.append("Sand escape path uses Darcy flow with an assumed exposed "
                        "area and path length; it shrinks as metal covers the cavity "
                        "wall, so use a low exposed fraction for a conservative check.")
    warnings.append("eta = 100 % is necessary but not sufficient for defect-free "
                    "filling: front turbulence and bubble entrainment can still "
                    "trap gas.")
    print("\n Notes:")
    for w in warnings:
        print(f"  * {w}")
    print()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
