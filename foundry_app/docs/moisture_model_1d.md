# 1D green-sand moisture model: equations and limits

## Model domain

The prototype is a planar 1 m² slab of uniform thickness, divided into uniform finite-volume cells. At the hot face it receives a measured interface-temperature history through a user-supplied contact heat-transfer coefficient. At the outer face it loses heat to the specified ambient temperature through a user-supplied convection coefficient. The casting-side gas boundary is closed; the outer face exchanges water vapour with ambient air at a user-specified relative humidity.

The interface-temperature history is a boundary condition. It is not a whole-field Cast result and does not make this model a coupled Cast simulation. If the boundary curve comes from a cast-side measurement, the contact coefficient represents the unmodelled contact/skin resistance and must be calibrated.

## Implemented physics

For each sand cell, sensible heat is advanced with a backward-Euler finite-volume conduction solve. Nonlinear Cp(T) and k(T) are updated with Picard iteration; the tridiagonal system is solved in O(N) time and memory. Without a table, `rho_dry * cp` is constant. With a Cp/k(T) table imported in the 3D tab, Cp and conductivity are linearly interpolated between rows and held at the nearest endpoint outside the table range. The thermal residual uses integrated sensible enthalpy `rho_dry * integral(Cp(T) dT)`; internal conductivity uses the harmonic mean at adjacent cells and boundary contact resistance uses the local cell conductivity. The 1D/3D project property table is shared.

`dH/dt = (q_left - q_right) / dx`, where `H = rho_dry * integral(Cp(T) dT)`.

Conductive face fluxes use scalar user-entered `k` or the optional table. Boundary faces use the contact and external convection coefficients. The user-selected maximum timestep controls temporal accuracy and cost; it is not reduced by the explicit Fourier stability limit. Vapour flow is solved with a backward-Euler, Picard-linearized Darcy diffusion operator using a tridiagonal M-matrix, so high permeability does not cause donor-cell depletion or explicit outflow retries. Nonlinear-iteration failure stops the run instead of clipping mass or silently accepting a non-converged step. The configured internal-step limit still applies.

Liquid water and water vapour are local inventories. Their sum changes only by Darcy vapour flow across cell faces and the external vent boundary. After the implicit heat and vapour solves, each cell is brought to instantaneous liquid/vapour equilibrium using the IF97 Region 4 saturation-pressure relation and a local energy balance:

`H(T_new) - H(T_star) + L * (m_v,new - m_v,star) = 0`

Vapour density is ideal-gas water vapour, `rho_v = p_v / (R_v T)`. Below water's critical temperature the model uses the IF97 Region 4 saturation curve; above it, remaining free water is treated as vapour and no liquid-vapour saturation line is evaluated. The model uses intrinsic permeability and a constant user-entered vapour viscosity in a Darcy mass flux:

`j_v = -(K / mu_v) * rho_v * grad(p_v)`

The model separately reports the liquid inventory decrease as gross evaporation, liquid inventory increase as condensation, and signed outer-boundary vapour flow as net venting. The spatial CSV contains cell values at each imported boundary timestamp and rates averaged over that output interval. A 1 m² cross-section is assumed for column totals.

The UI's entered initial moisture is interpreted as mobile/free water per unit dry sand mass, initialized in the liquid phase. Do not enter total measured moisture as though all of it were mobile without supporting measurement. Bound/clay water and later release are not represented, so the solver's water balance only covers its modeled liquid and vapour inventories.

## Assumptions and omissions

- One-dimensional planar heat and vapour flow; no curvature, corners, cores, gates, vents, or multidimensional bypass paths.
- The pore gas is pure water vapour. Dry-air pressure and mixture transport are omitted, so the partial-pressure gradient is used as the Darcy pressure gradient.
- Instantaneous local phase equilibrium; no evaporation/condensation kinetic coefficient, nucleation delay, capillary pressure, liquid migration, hysteresis, clay-bound water, or relative permeability.
- Constant dry-sand density, porosity, permeability and vapour viscosity. Cp and conductivity are constant unless the optional sourced Cp/k(T) table is supplied; table values are interpolated linearly and held at endpoints beyond its temperature range.
- Constant latent heat selected by the user; vapor sensible enthalpy, gas expansion work, radiation, binder decomposition and other generated gases are omitted.
- Outside heat loss is convection only. Radiation is not included.
- Water vapour is ideal. Ambient relative humidity and subcritical liquid/vapour equilibrium use IAPWS-IF97 Region 4. Above the critical point the model treats remaining free water as vapour; this does not make the ideal-gas or constant-property sand model validated at those temperatures.
- Above water's critical temperature, any remaining free liquid is converted to vapour under the constant-latent-heat approximation; near-critical and supercritical predictions are not validated.
- The UI labels water residuals above `max(1e-10 kg/m², 1e-8 × initial inventory)` or energy residuals above `1e-6 × max(|initial energy|, |net boundary heat|, 1 J/m²)` for review. These are numerical bookkeeping tolerances for included terms, not accepted physical prediction errors or independent validation.

## Required validation before engineering use

Use independently measured interface temperature, thermocouples at several depths, initial moisture, density, porosity, permeability, and heat-transfer boundary conditions. Compare predicted temperature and moisture/condensation fronts with instrumented planar benchmarks, then compare vented water vapour against a gas-flow/composition measurement. Repeat with grid and timestep refinement and a curved/core-like geometry. Keep calibration cases separate from validation cases. The implicit linear algebra and conservation closure now have automated unit checks, including high-permeability cases that previously required tiny explicit steps. This does not validate the phase-equilibrium or pure-steam Darcy closures. The prototype has not passed independent analytical conduction comparisons, systematic grid/timestep convergence, or instrumented foundry validation.

## Sources

- [IAPWS Industrial Formulation 1997 (IF97)](https://iapws.org/technical-guidance/release/IF97-Rev) — industrial water/steam property formulation and Region 4 saturation curve.
- [Fukusako et al. (1978)](https://doi.org/10.11279/imono.50.5_310) — heat/moisture transport model and geometry-specific green-sand experiments.
- [Schiebel et al. (2018)](https://doi.org/10.1007/s11242-017-0968-z) — observed transient water movement and condensation zones in foundry sand.
- [Sundaram et al. (2024)](https://doi.org/10.24425/afe.2024.149256) — permeability models for foundry sand, with reported applicability limits.
