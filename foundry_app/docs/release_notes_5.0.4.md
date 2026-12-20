# Development notes — regional vent-flow prototype

- Added a 3D steady Darcy pressure solve that attributes user-supplied regional gas flows to individually located vent outlets by source superposition.
- Reports the region-to-outlet flow matrix, source-cell gauge pressure, pressure margin against the current vent screen's allowable pressure, a pressure-field CSV, and a source/outlet conservation residual.
- Added validation for source locations/rates, outlet faces/positions, vent geometry, permeability, grid size, and outlet mass balance.
- This is a development prototype. It uses a full rectangular sand box, scalar isotropic permeability, fixed gas viscosity, incompressible low-gauge-pressure flow, and a linearized vent loss near 1 m/s. It does not import Cast mesh geometry, derive steam from per-surface temperature data, or implement Brinkman or Buckley–Leverett transport.
- Three manufactured-case tests cover source/outlet conservation, near-versus-far vent attribution, and invalid input handling. These are numerical implementation checks, not validation against foundry measurements.
- CSV formats and the validation work still required are documented in `docs/regional_vent_distribution.md`.
