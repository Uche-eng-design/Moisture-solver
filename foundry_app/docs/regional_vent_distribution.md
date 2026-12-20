# Regional gas-to-vent Darcy screen

## Purpose

The optional regional screen estimates how steady gas sources in a rectangular sand domain divide among located vents. It replaces nearest-vent assignment with a pressure solve on a Cartesian finite-volume network. Each source region is solved separately and its outlet flows are attributed by linear superposition.

## Input CSV files

`regional_gas_sources.csv` requires:

```csv
region_id,x_m,y_m,z_m,gas_flow_m3_s
hot-face-A,0.04,0.08,0.12,1.0e-7
```

Rows may share a region ID; their rates are added. Positions are in metres inside the mould-box coordinates. Gas flow rates must all be expressed at the same reference pressure and temperature.
Place each source coordinate in the first sand-side grid cell behind its cavity-surface region. The current grid does not subtract a cavity; do not place the source point in the casting cavity.

`vent_outlets.csv` requires:

```csv
vent_id,face,x_m,y_m,z_m,diameter_m,length_m,loss_coefficient
vent-top,z_max,0.10,0.12,0.30,0.004,0.08,1.5
```

`face` is one of `x_min`, `x_max`, `y_min`, `y_max`, `z_min`, or `z_max`. The vent centre must lie on that outer box face. Vent length and diameter are SI metres. `loss_coefficient` is optional and defaults to zero.

## Model

The steady low-gauge-pressure screen solves

`div((K/mu) grad(p)) + S = 0`

on the rectangular grid, where `S` is the localized regional volumetric source, `K` is the user-supplied scalar permeability converted from the vent tool's AFS value and applied isotropically, and `mu` is fixed to 1.8e-5 Pa·s. Every specified vent is a pressure outlet through a series resistance: a sand half-cell Darcy resistance plus a laminar circular-tube Poiseuille resistance. An optional entrance/exit loss is locally linearized around a 1 m/s reference velocity. The vent screen's allowable pressure is used only as a comparison threshold for the peak pressure in that source's cells.

Because the system is linear under these assumptions, the solver computes one pressure field per source region. It integrates each field's flow through each outlet, producing a region-by-vent allocation matrix. Total outlet flow must equal total source flow within the numerical tolerance or the run stops.

## Limits and validation

- This is a steady, incompressible, single-gas Darcy model. It neglects gas compressibility, transient storage, temperature/species-dependent viscosity, moisture-dependent permeability, cavity gas pressure, metal filling and interaction with the liquid metal.
- The domain is a full rectangular sand block. It does not yet subtract a cavity mesh or import CAD. Source coordinates are mapped to containing Cartesian cells; results depend on grid resolution.
- Regional gas flow is supplied by the user in CSV. The app does not yet derive these source terms from per-surface Cast temperatures or the Level 1 conduction/latent-heat model.
- Vent losses are a linearization near a fixed reference velocity, not a nonlinear pressure-flow curve. Treat vent-by-region fractions and pressure margins as exploratory.
- A positive local pressure margin is not a validated safety factor. It must be checked against instrumented pressure and exhaust-flow measurements for the actual sand, gas mixture, geometry and vent system.
- Before engineering use: verify source/outlet conservation on simple networks, compare symmetric and known-resistance cases, refine the grid until region-to-vent flow fractions stabilize, then compare local pressure and outlet flow with instrumented mould tests.

## Literature basis

- Doi, Yoshimura & Kokubo, [“Generation Mechanism of Gas Pressure in Green Sand Molds”](https://www.jstage.jst.go.jp/article/imono/52/10/52_10_597/_pdf/-char/en): measured spatial pressure/temperature, gas generation, moisture evaporation and zonal permeability; reported that Darcy's law reproduced pressure changes for their green-sand experiments.
- Kimatsuka & Kuroki, [“Mold Filling Simulation for Predicting Gas Porosity”](https://www.ihi.co.jp/en/technology/review_library/2007/40_02.html): modeled gas escape through sand and vents with cavity back-pressure, then compared filling patterns with X-ray observations.
- Wang et al., [“Study on the Gas Release of 3D-Printed Furan Resin Sand Core during the Casting Process”](https://doi.org/10.3390/ma16114152): measured gas pressure, exhaust speed and temperatures for defined core/vent geometries; the material system differs from green sand.
- Xu et al., [“Safety assessment of sand casting explosion accidents by testing cavity pressure of the sand mold to protect employee health”](https://pmc.ncbi.nlm.nih.gov/articles/PMC10869854/): reports measured vent-pressure changes with resin content and vent size.

These papers motivate pressure-field routing and measurement-based validation; they do not validate this application's grid resolution, outlet linearization, or predicted local pressure margins.
