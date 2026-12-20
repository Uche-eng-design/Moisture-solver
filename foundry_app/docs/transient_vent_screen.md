# Transient vent-capacity screen

## Purpose

This optional post-processing step places the experimental 3D moisture model's gross evaporation source beside the capacity from the existing vent-efficiency calculation. It is an upper-bound screening overlay. It does not feed pressure back into either solver and does not convert the moisture solver into a cavity/vent CFD model.

## Inputs and calculation

The user must first complete both a 3D moisture run and a vent-efficiency calculation. The user then aligns the vent report's fill interval to the moisture result time axis by entering the pour start time.

For each saved moisture output interval, the screen calculates steam volume flow at 1 atm as:

```text
Q_steam = Σ_cells (gross_evaporation_rate × cell_volume × R_v × T_cell / P_atm)
```

The interval demand is:

```text
Q_demand = pour_overlap_fraction × (metal_fill_flow + binder_gas_flow) + Q_steam
```

The binder flow comes from the legacy report's total binder gas mass, selected gas molar mass, vent-gas temperature, and fill time. Metal and binder flow are uniform during the fill interval. The fixed-capacity fraction is `min(1, Q_capacity(dP_allow) / Q_demand)`; it is undefined where demand is zero. Separate uncapped capacity-to-demand ratios and volumetric deficits preserve the amount of headroom or shortfall that the capped fraction hides.

When the saved vent report contains complete inputs, the app reconstructs the legacy vent-flow curve from the saved geometry, gas, permeability and vent-group values. For each interval it solves `Q_capacity(dP_required) = Q_demand` by bisection up to the legacy vent model's `DP_CAP`. It reports the quasi-steady required back-pressure and margin against the saved allowable back-pressure. If reconstructed capacity at the allowable pressure differs from the saved report by more than 1%, the app suppresses this pressure estimate and keeps the fixed-capacity screen available.

`gross_evaporation_rate` is averaged over the preceding moisture-model output interval. `T_cell` is the local cell temperature at that interval's end. This estimates ideal-steam volume at atmospheric pressure, not the cavity pressure or a compressible flow state. If a prescribed cavity-pressure history was used by the moisture model, each row also reports the resulting signed net sand-to-cavity mass transfer and an ideal-gas volume rate at the vent report's assumed gas temperature and 1 atm. That transfer is informational and is not included in the legacy capacity demand calculation.

## Interpretation limits

- The screen assumes all water that evaporates in the sand immediately enters the casting gas stream. It ignores later condensation and temporary vapour storage, so this is an upper-bound moisture demand assumption.
- The current 3D moisture model can calculate signed sand-to-cavity Darcy exchange only when an external cavity-pressure history is supplied. The legacy vent screen reports that exchange history but does not use it or solve for cavity pressure; it continues to assume all gross evaporation becomes immediate ideal-steam demand. Neither route predicts the complete physical path from wet sand through cavity gas to casting vents.
- The fixed-capacity fraction uses the saved legacy vent report. The optional pressure back-calculation evaluates its legacy flow curve, but holds gas mixture, gas temperature, buoyancy assumptions, and flow equations fixed. It does not predict changing gas composition or vent flow split.
- The optional back-pressure calculation evaluates the legacy quasi-steady incompressible vent curve independently for each interval. It does not model cavity gas storage or compressibility, and the pressure does not feed back into sand Darcy flux, evaporation, condensation, or vent-flow history.
- Binder gas and metal filling use the legacy average-rate assumption. A detailed generation-time history is not available from that calculation.
- The source model itself is an unvalidated research prototype. This screen is not a production vent-sizing or defect-prediction result.

The CSV contains interval bounds, gross evaporation, ideal-steam volume flow, metal and binder demand, total screened demand, fixed capacity, capped fractions, uncapped capacity-to-demand ratios, deficits, and optional quasi-steady required-pressure/margin fields. A JSON sidecar records the alignment, capacity, peak source rate, pressure-curve reconstruction status, and limitations.
