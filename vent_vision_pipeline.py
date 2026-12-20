#!/usr/bin/env python3
"""
Photo of a vent design -> Claude reads dimensions -> you confirm/correct ->
the script asks for everything the picture cannot give -> efficiency is solved.

    python vent_vision_pipeline.py photo.jpg [photo2.jpg ...]

Options:
    --answers answers.json       pre-answer any prompt (see README.md for keys)
    --mock-extraction raw.json   skip the API; use a saved extraction instead
    --save-extraction raw.json   save what Claude returned (raw tool output)
    --out report.json            save inputs and results as JSON
    --model NAME                 override the model (default claude-sonnet-5-5)
    --context "text"             extra hint sent to Claude with the images

Needs vent_efficiency_checker.py and claude_extract.py in the same folder.
The physics is done here in Python (not by Claude), using the same model as
vent_efficiency_checker.py.
"""

import argparse
import json
import math
import sys

from claude_extract import extract_vent_design, normalise_extraction
from vent_efficiency_checker import (
    DP_CAP, G, M_STEAM, P_ATM, Conditions, afs_to_perm_m2, ask, ask_optional,
)


# ------------------------------------------------------------- user prompts
class Asker:
    """Asks interactively, unless the answer is already in the answers file."""

    def __init__(self, answers):
        self.answers = answers or {}

    def num(self, key, prompt, default=None, **kw):
        if key in self.answers and self.answers[key] is not None:
            val = float(self.answers[key])
            if kw.get("integer"):
                val = int(val)
            print(f"{prompt}: {val}   (from answers file)")
            return val
        return ask(prompt, default=default, **kw)

    def opt(self, key, prompt):
        if key in self.answers:
            val = self.answers[key]
            shown = "skipped" if val is None else val
            print(f"{prompt}: {shown}   (from answers file)")
            return None if val is None else float(val)
        return ask_optional(prompt)

    def yes_no(self, key, prompt, default="n"):
        if key in self.answers:
            val = bool(self.answers[key])
            print(f"{prompt}: {'y' if val else 'n'}   (from answers file)")
            return val
        while True:
            raw = input(f"{prompt} (y/n) [{default}]: ").strip().lower() or default
            if raw in ("y", "yes"):
                return True
            if raw in ("n", "no"):
                return False
            print("  Please answer y or n.")


def source_tag(m):
    if not m or m["value"] is None:
        return "not found in image"
    return f"image: {m['basis']}, {m['confidence']} confidence"


# ------------------------------------------------------------ input gathering
def show_extraction(ex):
    print("\n" + "=" * 66)
    print(" WHAT CLAUDE READ FROM THE IMAGE(S)")
    print("=" * 66)
    print(f" Units on drawing: {ex['drawing_units']}"
          + (f"   Scale: {ex['scale_note']}" if ex["scale_note"] else ""))
    for k, m in ex["measures"].items():
        val = "-" if m["value"] is None else f"{m['value']:g}"
        note = f"  ({m['note']})" if m["note"] else ""
        print(f"   {k:32s}: {val:>9s}   [{m['basis']}, {m['confidence']}]{note}")
    if ex["vent_types"]:
        print("   Vents:")
        for i, v in enumerate(ex["vent_types"], 1):
            d, h = v["diameter_mm"], v["height_above_cavity_mm"]
            print(f"     type {i}: count={v['count']}, "
                  f"d={d['value']} mm [{d['basis']}, {d['confidence']}], "
                  f"height={h['value']} mm [{h['basis']}, {h['confidence']}]"
                  + (f"  - {v['description']}" if v["description"] else ""))
    else:
        print("   Vents: none identified")
    if ex["issues"]:
        print("   Points Claude flagged:")
        for issue in ex["issues"]:
            print(f"     * {issue}")
    print("\n Check each value against the part. Press Enter to accept a value in "
          "[brackets] or type a correction.\n")


def collect_inputs(ex, A):
    """Gather every input; image values are pre-filled as defaults."""
    p = {"provenance": {}}
    M = ex["measures"]

    def from_image(key, label, k):
        m = M.get(k)
        default = m["value"] if m else None
        val = A.num(key, f"{label} (mm) [{source_tag(m)}]", default=default,
                    strictly_positive=True)
        p["provenance"][key] = {
            "from_image": default is not None and val == default,
            "basis": m["basis"] if m else "not_visible",
            "confidence": m["confidence"] if m else "low",
        }
        return val

    print("-- Mould geometry --")
    p["L"] = from_image("box_length_mm", "Mould box length", "box_length_mm") * 1e-3
    p["W"] = from_image("box_width_mm", "Mould box width", "box_width_mm") * 1e-3
    p["Hb"] = from_image("box_height_mm", "Mould box height", "box_height_mm") * 1e-3
    p["h_cav"] = from_image("cavity_height_mm", "Vertical height of the cavity itself",
                            "cavity_height_mm") * 1e-3
    p["H_s"] = from_image("basin_top_to_cavity_bottom_mm",
                          "Height from top of basin to bottom of cavity",
                          "basin_top_to_cavity_bottom_mm") * 1e-3

    vol = M.get("cavity_volume_litres")
    p["V_cav"] = A.num("cavity_volume_litres",
                       f"Cavity volume (litres) [{source_tag(vol)}]",
                       default=vol["value"] if vol else None,
                       strictly_positive=True) * 1e-3

    print("\n-- Casting data (not in the picture) --")
    p["rho_sand"] = A.num("sand_density_kgm3", "Sand bulk density in the mould (kg/m3)",
                          strictly_positive=True)
    p["rho_m"] = A.num("metal_density_kgm3", "Molten metal density (kg/m3)",
                       strictly_positive=True)
    p["T_pour"] = A.num("pour_temp_C", "Pouring temperature (deg C)", minimum=100.0) + 273.15
    p["T_amb"] = A.num("ambient_temp_C", "Ambient temperature (deg C)", minimum=-40.0) + 273.15
    p["t_fill"] = A.num("fill_time_s", "Pour / fill time (s)", strictly_positive=True)

    print("\n-- Gas sources --")
    p["m_binder"] = A.num("binder_mass_kg", "Total mass of binder added to the sand (kg)",
                          minimum=0.0)
    p["comb_pct"] = A.num("binder_combustible_pct",
                          "Combustible content of the binder (% of binder mass)",
                          minimum=0.0, maximum=100.0)
    p["moist_pct"] = A.num("sand_moisture_pct", "Moisture content of the sand (% of sand mass)",
                           minimum=0.0)
    a_in = A.opt("cavity_area_cm2", "Cavity surface area in contact with sand (cm2); "
                 "skip to estimate from volume")
    p["A_cav"] = a_in * 1e-4 if a_in is not None else 6.0 * p["V_cav"] ** (2.0 / 3.0)
    p["alpha"] = A.num("sand_diffusivity_m2s", "Sand thermal diffusivity (m2/s) [assumption]",
                       default=5e-7, strictly_positive=True)
    p["M_comb"] = A.num("combustion_gas_molar_mass_gmol",
                        "Mean molar mass of binder combustion gas (g/mol) [assumption]",
                        default=28.0, strictly_positive=True) * 1e-3
    p["theta"] = A.num("gas_temp_fraction",
                       "Vent-gas temperature as a fraction of (pour - ambient) rise "
                       "[assumption]", default=0.3, strictly_positive=True, maximum=1.0)

    print("\n-- Mould permeability --")
    p["P_afs"] = A.num("permeability_afs",
                       "Sand permeability number (AFS; 0 to ignore the sand escape path)",
                       default=0.0, minimum=0.0)
    p["perm"] = afs_to_perm_m2(p["P_afs"]) if p["P_afs"] > 0 else 0.0
    p["A_perm"], p["L_perm"] = 0.0, 1.0
    if p["perm"] > 0:
        l_in = A.opt("sand_path_mm", "Typical sand thickness from cavity to outside of "
                     "mould (mm); skip to estimate (cavity assumed centred in box)")
        if l_in is not None:
            p["L_perm"] = l_in * 1e-3
        else:
            a_c = p["V_cav"] ** (1.0 / 3.0)
            p["L_perm"] = max((min(p["L"], p["W"], p["Hb"]) - a_c) / 2.0, 0.005)
        psi = A.num("exposed_fraction",
                    "Average fraction of cavity surface still exposed to sand during the "
                    "fill (0-1) [assumption]", default=0.5, strictly_positive=True,
                    maximum=1.0)
        p["A_perm"] = psi * p["A_cav"]

    print("\n-- Vents --")
    p["vents"] = collect_vents(ex, A)
    p["K"] = A.num("loss_coefficient_K", "Entrance + exit loss coefficient K",
                   default=1.5, minimum=0.0)

    print("\n-- Allowable back-pressure --")
    p["loss"] = A.num("gating_loss_Pa",
                      "Gating-system pressure loss (Pa; 0 if unknown, which is optimistic)",
                      default=0.0, minimum=0.0)
    return p


def collect_vents(ex, A):
    """Return [(n, d_m, H_m), ...]; image values are pre-filled as defaults."""
    if "vents" in A.answers:
        return [(int(v["n"]), float(v["d_mm"]) * 1e-3, float(v["h_mm"]) * 1e-3)
                for v in A.answers["vents"]]
    vents = []
    for i, v in enumerate(ex["vent_types"], 1):
        print(f"  Vent type {i} (as read from the image):")
        n = ask(f"    Number of vents of this type [{'image' if v['count'] else 'not found'}]",
                default=v["count"], minimum=1, integer=True)
        d = ask(f"    Diameter (mm) [{source_tag(v['diameter_mm'])}]",
                default=v["diameter_mm"]["value"], strictly_positive=True)
        h = ask(f"    Height above the cavity (mm) [{source_tag(v['height_above_cavity_mm'])}]",
                default=v["height_above_cavity_mm"]["value"], strictly_positive=True)
        vents.append((n, d * 1e-3, h * 1e-3))
    while True:
        more = input("  Add another vent type? (y/n) [n]: ").strip().lower() or "n"
        if more not in ("y", "yes"):
            break
        n = ask("    Number of vents of this type", minimum=1, integer=True)
        d = ask("    Diameter (mm)", strictly_positive=True)
        h = ask("    Height above the cavity (mm)", strictly_positive=True)
        vents.append((n, d * 1e-3, h * 1e-3))
    if not vents:
        print("No vents defined: nothing to evaluate.")
        sys.exit(1)
    return vents


# ----------------------------------------------------------------- solving
def build_conditions(p):
    """Validate physical input domains before constructing the vent screen."""
    positive = {
        "mould length": p["L"], "mould width": p["W"], "mould height": p["Hb"],
        "cavity volume": p["V_cav"], "cavity height": p["h_cav"],
        "basin height": p["H_s"], "sand density": p["rho_sand"],
        "metal density": p["rho_m"], "pour temperature": p["T_pour"],
        "ambient temperature": p["T_amb"], "fill time": p["t_fill"],
        "sand diffusivity": p["alpha"], "binder gas molar mass": p["M_comb"],
        "gas loss coefficient": p["K"], "cavity surface area": p["A_cav"],
        "sand path length": p["L_perm"],
    }
    if any(not math.isfinite(float(value)) or float(value) <= 0 for value in positive.values()):
        bad = [name for name, value in positive.items()
               if not math.isfinite(float(value)) or float(value) <= 0]
        raise ValueError("These values must be finite and greater than zero: " + ", ".join(bad) + ".")
    for key, label in (("m_binder", "binder mass"), ("comb_pct", "combustible binder fraction"),
                       ("moist_pct", "sand moisture"), ("P_afs", "AFS permeability"),
                       ("perm", "intrinsic permeability"), ("A_perm", "permeable area"),
                       ("loss", "gating loss")):
        value = float(p[key])
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{label.capitalize()} must be finite and non-negative.")
    if not 0 <= float(p["comb_pct"]) <= 100:
        raise ValueError("Combustible binder must be between 0 and 100%.")
    if not 0 <= float(p["moist_pct"]) <= 15:
        raise ValueError("Sand moisture must be between 0 and 15% for this screening model. Typical production green-sand targets are much lower; use your foundry's measured value.")
    if not 0 <= float(p["theta"]) <= 1:
        raise ValueError("Gas temperature fraction must be between 0 and 1.")
    if p["T_pour"] < p["T_amb"]:
        raise ValueError("Pour temperature must be higher than outside temperature.")
    if p["T_pour"] < 273.15:
        raise ValueError("Pour temperature must be at least 0 °C; enter Celsius in the screen.")
    if p["T_amb"] < 173.15 or p["T_amb"] > 373.15:
        raise ValueError("Outside temperature must be between -100 and 100 °C.")
    if p["T_pour"] > 3000:
        raise ValueError("Pour temperature is outside the supported screening range (maximum 2726.85 °C).")
    if p["rho_sand"] < 500 or p["rho_sand"] > 3000:
        raise ValueError("Sand bulk density must be between 500 and 3000 kg/m³; verify the units.")
    if p["rho_m"] < 500 or p["rho_m"] > 30000:
        raise ValueError("Liquid metal density must be between 500 and 30000 kg/m³; verify the units.")
    vents = p.get("vents")
    if not isinstance(vents, (list, tuple)) or not vents:
        raise ValueError("Add at least one vent group.")
    if len(vents) > 100:
        raise ValueError("Use no more than 100 vent groups in one calculation.")
    for index, vent in enumerate(vents, start=1):
        if len(vent) != 3:
            raise ValueError(f"Vent group {index} must have a count, diameter and height.")
        count, diameter, height = vent
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise ValueError(f"Vent group {index} count must be a positive whole number.")
        if any(not math.isfinite(float(value)) or float(value) <= 0 for value in (diameter, height)):
            raise ValueError(f"Vent group {index} diameter and height must be finite and above zero.")
        if diameter > 1.0 or height > 20.0:
            raise ValueError(f"Vent group {index} is outside the supported range; check that diameter and height are in metres.")

    V_box = p["L"] * p["W"] * p["Hb"]
    if p["V_cav"] >= V_box:
        raise ValueError("Cavity volume is not smaller than the mould box volume.")
    if p["H_s"] <= p["h_cav"]:
        raise ValueError("Basin top must be higher than the top of the cavity "
                         "(basin-to-cavity-bottom height must exceed the cavity height).")

    m_sand = (V_box - p["V_cav"]) * p["rho_sand"]
    delta = 2.0 * math.sqrt(p["alpha"] * p["t_fill"])        # heated skin thickness
    m_heated = min(m_sand, p["rho_sand"] * p["A_cav"] * delta)
    phi = m_heated / m_sand
    m_moist = m_heated * p["moist_pct"] / 100.0
    m_comb = p["m_binder"] * phi * p["comb_pct"] / 100.0
    m_gas = m_moist + m_comb
    n_gen = m_moist / M_STEAM + m_comb / p["M_comb"]
    M_gen = m_gas / n_gen if n_gen > 0 else 0.025
    T_gas = p["T_amb"] + p["theta"] * (p["T_pour"] - p["T_amb"])

    head = p["H_s"] - p["h_cav"]
    dP_all = p["rho_m"] * G * head - p["loss"]
    if dP_all <= 0:
        raise ValueError("Allowable back-pressure is zero or negative: the gating loss "
                         "consumes all the head, so no vent design can work.")

    c = Conditions(p["V_cav"], p["t_fill"], m_gas, M_gen, T_gas, p["T_amb"], p["K"],
                   dP_all, p["perm"], p["A_perm"], p["L_perm"])
    details = {"m_sand": m_sand, "m_heated": m_heated, "phi": phi, "delta": delta,
               "m_moist": m_moist, "m_comb": m_comb, "m_gas": m_gas, "head": head}
    return c, details


def evaluate_and_report(p, c, det):
    vents = p["vents"]
    eta = c.efficiency(vents)
    dP_req = c.required_dP(vents)
    n_total = sum(n for n, _, _ in vents)
    dP_all = c.dP_all

    print("\n" + "=" * 66)
    print(" RESULTS")
    print("=" * 66)
    print(f" Total gas flow to evacuate     : {c.Q_req:.3e} m3/s "
          f"(metal {c.Q_m:.2e} + gas {c.Q_g:.2e})")
    print(f" Gas evolved (steam + binder)   : {det['m_moist']:.4g} + {det['m_comb']:.4g} "
          f"= {det['m_gas']:.4g} kg  (heated skin {det['delta'] * 1000:.1f} mm, "
          f"{det['phi'] * 100:.2f} % of sand)")
    print(f" Vent-gas temperature           : {c.T_gas - 273.15:.0f} deg C")
    print(f" Gating height / dP_allow       : {det['head'] * 1000:.0f} mm / {dP_all:,.0f} Pa")
    vent_cap = c.vent_flow(vents, dP_all)
    sand_cap = c.Cp * dP_all
    print(f" Capacity at dP_allow           : {vent_cap:.3e} (vents, {n_total}) + "
          f"{sand_cap:.3e} (sand) = {vent_cap + sand_cap:.3e} m3/s")

    print("\n " + "*" * 62)
    print(f" EVACUATION EFFICIENCY  eta = {eta * 100:.1f} %")
    if eta >= 1.0:
        print(" VERDICT: PASS - the design passes all the gas within the allowable "
              "back-pressure.")
    else:
        print(f" VERDICT: FAIL - {100 * (1 - eta):.1f} % of the gas cannot leave; cavity "
              "pressure would exceed the allowable value (risk of blows / entrapment).")
    print(" " + "*" * 62)

    if dP_req is None:
        print(f"\n Back-pressure needed: more than {DP_CAP:,.0f} Pa (model limit)")
        dP_op = dP_all
    elif dP_req == 0.0:
        print("\n Back-pressure needed: ~0 Pa (no overpressure)")
        dP_op = 0.0
    else:
        print(f"\n Back-pressure needed: {dP_req:,.0f} Pa "
              f"({dP_req / dP_all * 100:.0f} % of allowable); "
              f"margin {dP_all / dP_req:.2f}")
        dP_op = min(dP_req, dP_all)

    total_op = c.total_flow(vents, dP_op)
    print(f"\n Vent breakdown at {dP_op:,.0f} Pa:")
    print("   Type |  n | d (mm) | H (mm) | v (m/s) | Mach | flow (m3/s) | share")
    max_mach = 0.0
    rows = []
    for i, (n, d, Hv) in enumerate(vents, 1):
        v = c.vent_velocity(d, Hv, dP_op)
        mach = v / c.a_sound
        max_mach = max(max_mach, mach)
        q = n * math.pi * d ** 2 / 4.0 * v
        share = q / total_op * 100 if total_op > 0 else 0.0
        rows.append({"type": i, "n": n, "d_mm": d * 1000, "h_mm": Hv * 1000,
                     "v_ms": v, "mach": mach, "flow_m3s": q, "share_pct": share})
        print(f"   {i:4d} | {n:2d} | {d * 1000:6.1f} | {Hv * 1000:6.0f} | {v:7.1f} "
              f"| {mach:4.2f} | {q:11.3e} | {share:4.0f} %")
    if c.Cp > 0:
        q = c.Cp * dP_op
        print(f"   sand |    |        |        |         |      | {q:11.3e} | "
              f"{q / total_op * 100 if total_op > 0 else 0:4.0f} %")

    scale = None
    if eta < 1.0:
        scale = c.diameter_scale_for_full(vents)
        print("\n To reach 100 % by enlarging every vent diameter:")
        if scale is None:
            print("   Even x10 is not enough: add vents, lengthen the fill time or "
                  "reduce the gas load.")
        else:
            sizes = ", ".join(f"{d * scale * 1000:.1f}" for _, d, _ in vents)
            print(f"   Scale all diameters by x{scale:.2f} -> new diameters (mm): {sizes}")

    notes = []
    weak = [k for k, v in p["provenance"].items()
            if v["from_image"] and (v["basis"] in ("scaled", "estimated")
                                    or v["confidence"] == "low")]
    if weak:
        notes.append("These values were taken from the image without correction and are "
                     "scaled/estimated or low confidence: " + ", ".join(weak)
                     + ". Verify them against the part.")
    if any(p["h_cav"] + Hv > p["H_s"] for _, _, Hv in vents):
        notes.append("A vent top is above the basin level: metal can only rise to basin "
                     "level, so that vent will not fill completely.")
    if max_mach > 0.3:
        notes.append("Vent Mach number > 0.3: incompressible model invalid; check choking.")
    if dP_all > 0.1 * P_ATM:
        notes.append("dP_allow exceeds 10 % of atmospheric pressure: incompressible "
                     "assumption is marginal.")
    notes.append("Gas mass uses a heated-skin estimate; it is the least certain input.")
    notes.append("Mould permeability was ignored (conservative)." if p["perm"] <= 0 else
                 "Sand escape path uses assumed exposed area and path length; use a low "
                 "exposed fraction for a conservative check.")
    notes.append("eta = 100 % is necessary but not sufficient for defect-free filling.")
    print("\n Notes:")
    for n_ in notes:
        print(f"  * {n_}")
    print()

    return {"eta": eta, "dP_allow_Pa": dP_all, "dP_required_Pa": dP_req,
            "Q_req_m3s": c.Q_req, "Q_vent_m3s": vent_cap, "Q_sand_m3s": sand_cap,
            "vents": rows, "diameter_scale_for_full": scale, "notes": notes}


# -------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="*", help="photo(s) or drawing(s) of the vent design")
    ap.add_argument("--answers", help="JSON file with pre-supplied answers")
    ap.add_argument("--mock-extraction", help="saved raw extraction JSON (skips the API)")
    ap.add_argument("--save-extraction", help="write Claude's raw extraction to this file")
    ap.add_argument("--out", help="write inputs and results to this JSON file")
    ap.add_argument("--model", help="model name (default claude-sonnet-5-5)")
    ap.add_argument("--context", default="", help="extra hint sent with the images")
    args = ap.parse_args()

    answers = {}
    if args.answers:
        with open(args.answers) as f:
            answers = json.load(f)

    if args.mock_extraction:
        with open(args.mock_extraction) as f:
            ex = normalise_extraction(json.load(f))
    elif args.images:
        print(f"Sending {len(args.images)} image(s) to Claude ...")
        try:
            ex = extract_vent_design(args.images, model=args.model, context=args.context)
        except Exception as exc:                          # noqa: BLE001
            print(f"\nCould not read the image(s): {exc}", file=sys.stderr)
            sys.exit(1)
    else:
        ap.error("give at least one image, or --mock-extraction")

    if args.save_extraction:
        with open(args.save_extraction, "w") as f:
            json.dump(ex["_raw"], f, indent=2)

    show_extraction(ex)
    A = Asker(answers)
    try:
        p = collect_inputs(ex, A)
        c, det = build_conditions(p)
    except ValueError as exc:
        print(f"\n{exc}")
        sys.exit(1)
    result = evaluate_and_report(p, c, det)

    if args.out:
        inputs = {k: v for k, v in p.items() if k != "vents"}
        inputs["vents"] = [{"n": n, "d_m": d, "h_m": h} for n, d, h in p["vents"]]
        with open(args.out, "w") as f:
            json.dump({"inputs": inputs, "results": result}, f, indent=2)
        print(f" Saved to {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
