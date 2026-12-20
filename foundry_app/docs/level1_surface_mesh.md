# Level One surface mesh heat and gross evaporation estimate

## What it does

Level One maps a supplied triangular cavity surface mesh to one independent, transient 1D sand column per triangle. It reads a mould-side nodal temperature history, averages the three vertex temperatures for each triangle at each frame, and computes each triangle's area from its three coordinates:

`A = 0.5 * |(b - a) × (c - a)|`

The sum is the exact area of the supplied piecewise-planar mesh. It is not necessarily the exact CAD area: the mesh may approximate curved surfaces, omit faces, include non-cavity faces, or have uncertain units. Mesh selection and region labels remain the user's responsibility.

For each sand column, the heat equation is advanced with backward Euler in time and a tridiagonal implicit solve in depth. Cp(T) and k(T) are piecewise-linear tables when available; table endpoints are held outside the stored temperature range. User wet/dry conductivity values define a wet-to-dry scale ratio applied to the Cast/reference k(T) curve. Mobile water adds an apparent heat-capacity term across a selected evaporation temperature band. Water removed from the cell becomes an immediate gross steam source. Each triangle is independent, so outputs can be summed by user-supplied region name.

The app writes:

- `level1_element_history.csv`: time, triangle ID and region, exact facet area, centroid, boundary temperature, net heat rate/energy and gross steam rate/cumulative gross steam.
- `level1_region_history.csv`: area-weighted geometry plus region totals at every input time.
- `level1_assumptions.json`: every numeric input, source file, property-table coverage, calculation method, assumptions, work estimate and energy residual.

## Required input CSV schemas

Export the selected mould-side component and convert or select columns to these exact names. Extra columns are allowed in the temperature file.

`surface_nodes.csv`

```csv
node_id,x_m,y_m,z_m
101,0.0,0.0,0.0
102,0.1,0.0,0.0
103,0.0,0.1,0.0
```

Coordinates must be metres. Node IDs must match the temperature and triangle files exactly.

`cavity_triangles.csv`

```csv
element_id,region_id,node1_id,node2_id,node3_id
501,side_wall,101,102,103
```

Only include triangles on the cavity surface of the mould component. Give each triangle a non-empty, unique element ID and each region a useful name. Any triangular surface can be computed, but the solver does not identify cavity faces from a full volume mesh.

`mould_temperature.csv`

```csv
node_id,time_s,temperature_c
101,0,25
101,1,145
102,0,25
102,1,147
103,0,25
103,1,143
```

Times are physical seconds and temperatures are Celsius. Each referenced mesh node must have a value at every shared time. There must be at least two frames. Do not mix casting/metal nodes into the mould-surface selection. For HyperView results, select and verify the mould component, normalize the export to these columns, and validate several values against HyperView before use. Native H3D is not read by this workflow.

## Defaults and assumptions shown to the user

Defaults in the interface are starting assumptions, not measured batch properties. The user can replace them. The selected Inspire Cast material supplies reference density, Cp(T), and k(T) if a local Cast library is available; otherwise the workbench may show its documented published reference. This is not a mould-batch measurement. Mobile water defaults to 0.03 kg/kg dry sand unless changed; total moisture is not automatically treated as mobile water. The wet and dry conductivity fields initially equal the selected Cast reference at its reference temperature, so the wet/dry ratio is 1 until changed.

The run review and sidecar JSON identify these model choices:

- constant dry bulk density; temperature-dependent Cp and k only where a selected table exists; endpoint hold outside the table range;
- one-dimensional heat flow normal to each facet, with no lateral conduction between facets;
- uniform mobile water per dry-sand mass through the configured depth;
- evaporation fraction rises linearly across the chosen apparent-heat-capacity band (default 95–105 °C) and uses water latent heat (default 2.256 MJ/kg);
- vapor is removed immediately at the generation point. There is no vapor storage, inter-element flow, condensation or vented-flow computation;
- the far face is adiabatic by default, or uses the selected ambient convection coefficient; radiation and contact resistance are not part of this solver;
- nodal temperature averages represent the facet boundary trace; topology, component identity, units, physical-time mapping, and region membership are accepted as supplied;
- the mesh/simulation are compatible only if they refer to the same node identity and mould component.

The internal-work preflight is `time steps × triangle count × depth cells`, capped by the configured 50 million cell-step budget. The output energy residual checks numerical bookkeeping for the included terms; it is not experimental validation.

## What the papers support, and what they do not

The papers guide the chosen minimum physics and the later validation plan. They do not validate this code or establish that a single latent band predicts real mould steam rates.

1. Fukusako, Ohnaka, Yashima & Matsuura, “Numerical Analysis of Moisture and Temperature Distribution in Green Sand Mold,” 1978, DOI [10.11279/imono.50.5_310](https://doi.org/10.11279/imono.50.5_310). Their model and experiments treat conduction and steam condensation as important and report interface-shape effects. This supports why Level One is explicitly a reduced conduction/evaporation stage and why geometry matters; it demonstrates that condensation and shape interactions omitted here matter to the full problem.
2. Katashima & Matsuura, “Analysis of Heat Transfer in Dry Zone of Green Sand Mold,” 1974, DOI [10.11279/imono.46.1_19](https://doi.org/10.11279/imono.46.1_19). The work relates heat passing through the dry zone to movement of the moisture-change boundary. It motivates an explicit latent-heat representation but does not determine a universal 95–105 °C band.
3. Ignaszak & Popielarski, “Identification of the Moisture Distribution in the Intensively Heated Porous Sand Mould,” 2016, DOI [10.4028/www.scientific.net/DDF.367.121](https://doi.org/10.4028/www.scientific.net/DDF.367.121). Their layer-by-layer gravimetric experiment reports a moisture-transfer/over-moisture region. It motivates regional water measurements as a later validation target; Level One cannot predict that moisture redistribution.
4. Popielarski & Ignaszak, “Effective Modelling of Phenomena in Over-Moisture Zone Existing in Porous Sand Mould Subjected to Thermal Shock,” 2016, DOI [10.1007/978-3-319-19767-8_10](https://doi.org/10.1007/978-3-319-19767-8_10). Their coupled/empirical discussion highlights coupled temperature and humidity fields and substitute properties. The present Level One calculation omits those fields.
5. Khalifa & Mzali, “Study of the effect of green sand properties on thermal conductivity variation of sand mould,” 2024, DOI [10.1186/s44147-024-00493-9](https://doi.org/10.1186/s44147-024-00493-9). Their measurements show conductivity varies with moisture, compactibility, active clay and permeability. This supports using actual material tables and explicitly exposing wet/dry conductivity assumptions; the paper's mixes cannot be treated as a user's batch calibration.
6. Sundaram, Svidró & Diószegi, “Thermal Analysis and Gas Generation Measurement of Foundry Sand Mixtures,” 2025, DOI [10.1007/s40962-024-01417-2](https://doi.org/10.1007/s40962-024-01417-2). Their repeatable measurement approach treats temperature and gas generation together and identifies water and binder as sources. It supports a future measured gas-generation comparison; Level One includes water only and no binder chemistry.
7. Wielgosz et al., “Gas analysis system for studying sand mold’s atmosphere during steel casting,” 2025, DOI [10.1016/j.mex.2025.103366](https://doi.org/10.1016/j.mex.2025.103366). Their in-situ gas analyzer was compared against reference mixtures and µGC. This supports independent gas measurement as a validation route, not the claim that modeled gross evaporation equals measured vent flow.
8. Sun & Chao, “An Investigation into the Effective Heat Transfer Coefficient in the Casting of Aluminum in a Green-Sand Mold,” 2009, DOI [10.2320/matertrans.MRA2008364](https://doi.org/10.2320/matertrans.MRA2008364). Their thermocouple study motivates measured thermal traces and independent temperature checks; it does not validate the Level One moisture closure.

## Numerical and physical gates

The solver unit checks cover exact facet area on a known triangle, a dry-conduction energy closure, nonnegative steam limited by supplied mobile-water inventory, and exact per-region summation. Before engineering use, add analytic semi-infinite conduction comparison, time/depth refinement, imported-mesh coverage fixtures, and then instrumented mould/sand measurements. Compare temperatures at locations not used as boundary conditions and measure moisture/gas separately; an energy-ledger pass alone is insufficient.
