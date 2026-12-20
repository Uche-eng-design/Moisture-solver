# Coupled sand gas and liquid transport: research and implementation

## What the papers support

The foundry literature supports a coupled heat-and-mass model with time- and temperature-dependent gas sources, measured gas permeability, and explicit storage/pressure. It does not support universal binder yields or using one fixed gas-generation pulse for every recipe.

- Fukusako et al. compared a green-sand heat/moisture model with aluminum and gray-iron casting experiments. They identified dry, vapour-transport, condensation, and initial-moisture regions; both steam-mediated heat transfer and conduction mattered in the condensation zone. [Paper, *Numerical Analysis of Moisture and Temperature Distribution in Green Sand Mold* (1978)](https://doi.org/10.11279/imono.50.5_310).
- Kirchebner et al. measured inorganic-core gas release and permeability. They describe vapour migration into colder regions, condensation, delayed gas release, and the resulting pressure build-up; the paper warns that a fixed 100 °C condensation threshold is only an approximation because saturation temperature depends on pressure. [Paper, *A Test Stand for Quantifying the Core Gas Release and the Gas Permeability of Inorganically-Bound Foundry Cores* (2024 issue)](https://doi.org/10.1007/s40962-023-01090-x).
- Matsushita et al. fit multiple apparent first-order binder reactions from TG/DTA measurements and found substantially higher predicted core pressure than with an average-reaction model. Binder reaction parameters therefore need to come from the actual binder recipe and thermal-analysis data. [Paper, *Kinetic Model for the Decomposition Rate of the Binder in a Foundry Sand Application* (2024)](https://doi.org/10.24425/afe.2024.151289).
- Sundaram et al. developed a repeatable foundry-sand gas-generation/thermal-analysis method that measures gas rate, volume, temperature response, and absorbed heat. It is a practical source of calibration and blind-validation measurements. [Paper, *Thermal Analysis and Gas Generation Measurement of Foundry Sand Mixtures* (online 2024; journal issue 2025)](https://doi.org/10.1007/s40962-024-01417-2).
- Sundaram et al. compared permeability models against foundry-core measurements and micro-CT. Their results support measured or microstructure-derived local permeability; grain size, porosity, shape, compaction/density, binder bridges, pore surface and tortuosity affect the result. A single AFS number is not a spatially resolved permeability tensor. [Paper, *Evaluation of Permeability Models for Foundry Molds and Cores in Sand Casting Processes* (2024)](https://doi.org/10.24425/afe.2024.149256).
- A peer-reviewed, non-isothermal porous-medium/free-flow formulation solves component mass balances, total gas storage, energy, multiphase Darcy flow, and interface flux continuity for air and water. It assumes slow flow/creeping conditions and local thermodynamic equilibrium, and discusses Forchheimer/Brinkman or Navier–Stokes extensions where those assumptions fail. [Mosthaf et al., *A coupling concept for two-phase compositional porous-medium and single-phase compositional free flow* (2011)](https://doi.org/10.1029/2011WR010685).
- Non-isothermal water evaporation/condensation models for porous media couple gas-phase transport, heat transfer, and phase exchange; model comparison and experimental validation matter because equilibrium and finite-rate transfer can produce different fronts. [Zanoni et al., *Multiphase modelling of water evaporation and condensation in an air-heated porous medium* (2022)](https://doi.org/10.1016/j.applthermaleng.2022.118516).
- Richards flow is the appropriate continuum starting point for capillary-driven, variably saturated liquid movement. van Genuchten–Mualem retention and relative-permeability curves are parameterizations, not foundry-sand constants; their parameters must be measured for the rammed recipe and relevant temperature/history. See [van Genuchten (1980)](https://doi.org/10.2136/sssaj1980.03615995004400050002x) and [Celia et al. (1990), mass-conservative numerical solution](https://doi.org/10.1029/WR026i007p01483).
- A mold-filling study explicitly solved gas storage in cavity volumes and Darcy discharge through the sand/vents, and compared predicted pressure/filling with X-ray observations. It shows cavity back-pressure depends on fill-time, cavity volume, sand/coating resistance, and available vents; pressure cannot be inferred from a steady vent-capacity ratio alone. [Kimatsuka et al., *Mold Filling Simulation with Consideration of Backpressure* (2004)](https://doi.org/10.11279/jfes.76.5_374).

## Model equations selected

For component `k` in the gas mixture, the porous-domain balance is

`d(epsilon * Sg * c_g * y_k)/dt + div(N_k) = q_k + Gamma_k`

where `c_g = p/(R_u*T)`, `y_k` is gas mole fraction, `q_k` includes measured/fitted binder and water-vapour sources, and `Gamma_k` transfers water between liquid and gas. Species flux combines Darcy advection and effective diffusion:

`N_k = c_g*y_k*u_g - epsilon*Sg*c_g*D_eff*grad(y_k)`

The total gas velocity starts with Darcy flow,

`u_g = -(K*k_rg/mu_g) * grad(p_g)`

and can include a calibrated Forchheimer term, `-grad(p) = (mu/K)u + beta*rho*|u|u`. Brinkman/NS is reserved for domains or interfaces where shear/free-flow effects matter; using it across all compacted sand would add parameters and boundary conditions without foundry-specific evidence.

The liquid balance is

`d(epsilon*Sl*rho_l)/dt + div(rho_l*u_l) = -Gamma_evap`

with `u_l = -(K*k_rl/mu_l)*(grad(p_l) - rho_l*g)` and `p_g-p_l = p_c(Sl)`. van Genuchten–Mualem curves provide candidate `p_c(Sl)` and `k_rl(Sl)` relationships, but only after recipe-specific retention/permeability data are supplied. Hysteresis, clay-bound water, and thermal changes to retention remain additional model needs.

The cavity is a dynamic gas volume, not a prescribed pressure boundary:

`d(n_c)/dt = sum(interface molar inflow) - sum(vent molar outflow) + source_c`

`p_c*V_c(t) = n_c*R_u*T_c`

During filling, `V_c(t)` must come from the moving melt/free-surface history. Pressure feedback then appears as a boundary pressure in porous sand and, ultimately, in the melt free-surface calculation. A postprocessed temperature history alone does not provide this moving free surface or melt-pressure coupling.

## What is now implemented in the code

- `foundry_app/richards_flow.py`: a conservative, implicit 1D Richards column using SciPy BDF, van Genuchten retention and Mualem relative permeability.
- `foundry_app/richards_flow_3d.py`: a conservative, implicit 3D structured-grid Richards solver with X/Y/Z directional saturated conductivity, voxel-mask support, gravity, and no-flow boundaries. The PySide6 workflow can run it on the same grid and time points beside the heat/steam solve. It remains isothermal and does not feed liquid flux or enthalpy back into heat, evaporation, or condensation.
- `foundry_app/coupled_gas_network.py`: transient node gas inventories with ideal-gas compressibility, species mole balances, upwind advection, effective Fick diffusion, Darcy or Darcy–Forchheimer edges, and fixed ambient vent reservoirs. A cavity pressure is represented by a node connected to sand nodes and vents. The API accepts a prescribed gas-volume history, allowing cavity compression when a user supplies melt-fill volume vs time; it does not calculate the melt front or feed pressure back into Inspire Cast.
- `foundry_app/coupled_moisture_gas.py`: a partitioned pressure iteration between the 3D heat/steam result and a two-node aggregate-sand/cavity gas network. Mould-to-cavity steam transfer is entered into the cavity water-vapour inventory, the resulting cavity water-vapour partial pressure is fed back to the mould boundary, and the loop stops on a pressure tolerance or reports non-convergence. This is a reduced-order pressure coupling, not one monolithic conservative implicit step.
- The gas module includes adapters for interval steam source rates from the current 3D moisture model and per-cell binder reaction release from `binder_kinetics.py`. Binder gas species and molar masses must be explicitly mapped. The current GUI coupled path has dry air and steam only; binder source histories are not yet connected.
- `foundry_app/simulation_data.py` and the Results → Gas field tab define a saved NPZ field contract, asynchronous field-by-field compatibility checks, and time-selectable XY/XZ/YZ slices. The derived reference-volume map is steam only; binder gas inventory, total gas pressure, and gas-porosity susceptibility are unavailable unless a simulation file actually contains those fields.
- NumPy is used for field/source assembly; SciPy BDF with sparse Jacobian structure is used for the stiff storage/transport ODEs. Vent geometry supports a laminar circular-tube conductance; high-Reynolds or complex vent flow needs a calibrated Forchheimer law or a resolved free-flow model.

## Inputs the user must supply

1. Sand/core-specific total and directional permeability, ideally by region; density, porosity, gas temperature and mixture viscosity.
2. For liquid flow: measured water-retention curve, residual/saturated water content, saturated hydraulic conductivity, and wetting/drying hysteresis if present.
3. For binder gas: binder mass by cell, TG/DTA-derived kinetic reactions, gas yields and product composition from evolved-gas analysis; reaction heat where it is material.
4. For the GUI pressure loop: measured/geometry-derived aggregate sand-to-cavity conductance and cavity-to-vent conductance, plus an estimated/measured constant cavity-gas temperature. The first UI exposes a linear conductance model; high-Re or complex vent losses need measured nonlinear curves.
5. For cavity coupling: cavity gas volume and temperature, metal/free-surface volume history, interface locations, and time-dependent mould boundary temperatures.
6. Validation traces: measured pressure at sand/cavity points, gas flow/composition at vents, temperature at sand depths, and pre/post moisture distribution.

## Verification and validation still required

The gas pressure loop, companion Richards run, and NPZ field viewer are connected to the PySide6 workflow. The liquid solver is not yet coupled back to the heat/steam state integrator. Tests were run using the Python 3.8/NumPy 1.22/SciPy 1.6 runtime bundled with Inspire Cast 2024.1: all 65 unit tests passed. This verifies tested code paths, not the physical model. Before release, compare Richards flow against an independent published infiltration/drainage benchmark, compare gas flow against independent pressure-flow measurements, and test spatial/refinement convergence.

Then couple water phase transfer, binder reaction enthalpy/species, liquid redistribution, gas pressure, cavity storage, and vent outflow in one conservative implicit time step. Verify against the 2024 gas-generation/permeability apparatus and at least one instrumented casting, using a blind case separate from parameter fitting. The user previously reported Inspire Cast only and no representative fixture yet; without a real Cast fixture and measured validation set, this work remains an experimental research solver, not a commercial-grade product.
