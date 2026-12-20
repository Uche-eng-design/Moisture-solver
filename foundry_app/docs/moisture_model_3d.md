# 3D structured-grid moisture model: experimental stage

## What the current 3D option represents

The workbench has an experimental Cartesian 3D model. Its arrays use `(z, y, x)` order and are uniform in each direction. In the default mode, a measured hot-face temperature history is imposed on the `x-min` face through a contact coefficient; it can be uniform over the face or use the guided HyperView node-plane mapper. The mapper requires a user-selected result subcase, plane, and units, normalizes the two source coordinate ranges to the rectangular face, and uses inverse-distance weighting to estimate temperatures at face-cell centers. Time can come from numeric labels with a chosen unit or from a `subcase_id,simulation_id,time_s` mapping CSV. The GUI exposes the maximum implicit timestep; the selected value controls temporal resolution and run time, not explicit-scheme stability.

An optional cavity mode takes an axis-aligned bounding box from the Geometry tab and voxelizes a box, cylinder, or sphere by cell-centre inclusion. Every included cavity voxel is removed from the sand volume as a full cell; curved boundaries therefore become stair-step surfaces, with no cut-cell volume or surface-area correction. The geometric cavity volume shown by the Geometry tab is analytic, while the solver cavity volume is the count of included voxels times cell volume and can differ substantially on coarse grids. The solver's external mould remains a rectangular Cartesian block.

The cavity thermal boundary can be one scalar interface-temperature history shared by all cavity/sand faces or six histories from CSV columns `time_s,x_min_c,x_max_c,y_min_c,y_max_c,z_min_c,z_max_c`. For curved cavities, the six histories are assigned by the Cartesian normal direction of each voxelized interface face; they are direction sectors, not six physical wall patches. Six spatially varying HyperView fields remain box-only: the mapper selects six planar cavity-bounds surfaces and interpolates temperatures at the cavity-adjacent grid locations. It requires source coordinates aligned to the Geometry-tab mould origin and axes, common physical time samples, at least 90% in-plane node coverage, and consistent node IDs/coordinates across frames. This does not register or conform the model grid to CAD.

Cavity faces are gas-tight unless the user supplies `time_s,cavity_vapour_pressure_pa` data in Pa. Supply water-vapour partial pressure; total cavity pressure including dry air is unsupported. Under the pure-steam assumption, the supplied value also represents the gas pressure used by the cavity exchange formula. Darcy flux crosses each sand/cavity face using this prescribed pressure and sand half-cell resistance; signed net sand-to-cavity exchange is reported. This boundary pressure is externally imposed: the model does not compute cavity gas storage, temperature, vent pressure drop, or pressure feedback. Reported outer venting remains through selected exterior block faces. There is no metal domain, metal energy balance, core, gate, vent channel, or imported mesh.

## Included equations and numerical method

Sensible heat uses a backward-Euler finite-volume conduction update on the structured grid:

`rho_dry cp dT/dt = div(k grad(T))`

The scalar Materials-tab/input values remain the default. An optional CSV can supply `temperature_c,cp_j_kgk,conductivity_w_mk`; values are linearly interpolated between rows and held at the nearest measured endpoint outside the table range. Conductivity is evaluated at adjacent-cell temperatures and combined harmonically for sand/sand conduction; the interface half-cell resistance uses each sand-cell conductivity. Cp is integrated piecewise to sensible enthalpy and the thermal step inverts that enthalpy, so phase equilibrium and the energy residual use the same Cp(T) relation. The enthalpy reference extends the first Cp value from 0 K to 0 °C. Dry bulk density, porosity and permeability remain constant. The table must be measured/source-documented and cover the relevant temperature range; endpoint holding is a numerical extension, not evidence that the material property stays constant there.

In default mode, the supplied x-min temperature is coupled through a series contact/half-cell resistance and the other five faces use convection in series with the outer half-cell conduction resistance. In cavity mode, sand cells adjacent to cavity voxels exchange heat through the same contact/half-cell resistance with the corresponding cavity-wall history; all six mould exterior faces use convection. The user maximum timestep controls accuracy and cost. The implicit method removes the explicit Fourier stability limit, but nonlinear property iterations can fail and the internal-step cap still applies.

The stored water consists of mobile liquid and ideal water vapour. The configured initial moisture is interpreted as mobile/free water per unit dry sand mass, initialized in the liquid phase; total measured moisture must not be assumed fully mobile without evidence. Bound/clay water and later release are not represented. Initial vapour inventory is set from the ambient-RH partial pressure evaluated at the initial sand temperature. Pore vapour pressure is obtained from `p_v = rho_v R_v T / porosity`. Internal vapour mass flux uses a Darcy approximation:

`j_v = -(1 / mu_v) rho_v diag(Kx, Ky, Kz) grad(p_v)`

The optional 3D inputs `Kx`, `Ky`, and `Kz` are constant diagonal intrinsic-permeability components aligned with the mould's global X/Y/Z axes. Leave all three blank to use the scalar isotropic `K` input. Partial directional input is rejected. The model does not infer directional permeability from grain shape, compaction, or geometry; enter measured directional values with documented test orientation. Off-diagonal tensor terms, spatially varying permeability, moisture-dependent relative permeability, and local grain-scale flow are not represented. In 1D the scalar permeability applies along the column axis.

Finite-volume face fluxes are equal and opposite between neighboring sand cells. Open outer faces exchange vapour with an ambient partial-pressure boundary calculated from temperature and relative humidity. If supplied, the cavity water-vapour partial-pressure history drives boundary fluxes at each sand/cavity interface; the sand-side mass change and signed boundary transfer use the same integrated flux. Positive exchange means mass leaves sand for the imposed pressure reservoir; negative exchange means the prescribed reservoir supplies vapour to sand. Internal Darcy transport and reservoir exchange use backward-Euler sparse finite-volume systems with Picard-updated gas mobility, so there is no explicit donor-cell depletion clipping or retry. Nonlinear iteration or linear-solver failure stops the run; the internal-step limit still applies.

After heat and vapour transport, each cell is brought to instantaneous local liquid/vapour equilibrium using a vectorized IF97 Region 4 saturation relation and bisection on sensible-plus-latent energy. Each saved output frame contains temperature, liquid water, vapour water, vapour partial pressure, and gross evaporation/condensation rates averaged over the preceding output interval (the initial frame rates are zero). The CSV export includes cell indices, cell-center coordinates, and each saved field.

The reported total water and included-term energy residuals are:

`water_error = final_sand_water + net_outer_venting + signed_sand_to_cavity_transfer - initial_sand_water`

`energy_error = final_sensible_plus_latent - initial_sensible_plus_latent - net_boundary_heat + latent_heat * (net_outer_venting + signed_sand_to_cavity_transfer)`

These check the bookkeeping for the terms represented. They do not establish physical accuracy.

## Important limitations

- The optional cavity mode supports axis-aligned box/cylinder/sphere shapes defined by bounding dimensions; it does not import STEP surfaces or Cast mesh connectivity. Cell-centre rasterization can shift boundaries, eliminate small cavities, and misrepresent curved-cavity volume/area at coarse resolution. Cavity exchange relies on a user-supplied pressure history and does not close cavity mass/energy balance or predict vent flow or pressure feedback. The imposed pressure reservoir is external to sand-water/energy inventories.
- Default mode has one prescribed hot x-min face or one mapped source plane. Cavity mode accepts one shared history, six Cartesian-direction histories, or six mapped spatial fields for box cavities only. Spatial mapping assumes global coordinate alignment and does not register CAD or automatically identify the metal/sand interface. It cannot solve the metal, use imported mesh connectivity, or conduct gas through cavity-side vents. The moisture-enrichment diagnostic follows Cartesian rays from voxelized interface faces; for curved cavities, it reports orientation bins rather than physical walls and can overstate thickness where the surface normal is oblique.
- Pure water vapour is treated as the entire pore gas. Dry-air pressure, gas-mixture diffusion, compressibility coupling, and gas sensible enthalpy are absent.
- Directional permeability is restricted to a user-specified diagonal tensor aligned with global block axes; it does not rotate with local mould geometry or infer an axis from grain-orientation data.
- Liquid water does not migrate. Capillary pressure, unsaturated relative permeability, bound/clay water, hysteresis, and evaporation/condensation kinetics are absent.
- Constant sand density, porosity, permeability, gas viscosity, and latent heat. Cp and conductivity may be temperature-dependent only when the optional sourced CSV is supplied; otherwise both remain scalar constants.
- Water sensible heat storage is omitted; the sensible heat capacity term represents dry sand only.
- Heat transfer uses conduction and convection only; radiation, chemical gas generation, binder decomposition, and metal solidification are not modeled.
- The solver limits the grid to 20,000 cells and estimated saved field storage to 256 MiB. Each implicit step rebuilds sparse systems and performs iterative linear solves; large grids or many short timesteps can still be slow. It is not optimized for production-scale meshes.
- The prototype has not been benchmarked against an independent analytical solution or instrumented foundry experiment. It has not passed mesh/time refinement studies or a numerical validation suite. Do not use its rates or fields as engineering predictions.

## Work required before engineering use

First verify conservation and expected limiting cases against independently calculated solutions, then perform grid/timestep convergence studies. Compare temperature, moisture-front position, condensate layer and measured vent gas against instrumented sand-block tests. The application now has separate gas-network and Richards-column research components, but these still need to be integrated with the heat/phase solver so that pressure, evaporation/condensation, liquid flow, binder heat/species, cavity storage, and vent flow close in one transient balance. Temperature-dependent density/transport, non-box cavity/vent geometry, and solver-mesh mapping also remain. Keep calibration and validation runs separate and report uncertainty ranges. A real Inspire Cast run is still needed to confirm the post-processing data route and six-wall mapping against representative result values.

## Sources

- [IAPWS Industrial Formulation 1997 (IF97)](https://iapws.org/technical-guidance/release/IF97-Rev)
- [Fukusako et al. (1978)](https://doi.org/10.11279/imono.50.5_310)
- [Schiebel et al. (2018)](https://doi.org/10.1007/s11242-017-0968-z)
- [Sundaram et al. (2024)](https://doi.org/10.24425/afe.2024.149256)
