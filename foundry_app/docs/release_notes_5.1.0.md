# Release 5.1.0 — mesh-based Level One estimate

- Added a Level One surface-mesh workflow to the PySide setup page. It reads a mould surface node CSV, triangle connectivity/region CSV, and nodal mould-temperature history CSV.
- Computes planar triangle facet areas directly from mesh vertices and reports the total supplied-surface area.
- Runs one implicit transient 1D sand column per facet, uses selected Cast/reference Cp(T) and k(T) tables when available, spreads latent heat through a user-visible evaporation band, and exports element and regional heat/gross-steam histories.
- Requires an explicit confirmation review showing the chosen material references, mobile-water amount, wet/dry conductivity, initial/ambient conditions, far boundary and latent band before each run. Writes all values and model assumptions to `level1_assumptions.json`.
- Added a 50-million cell-step preflight and export sidecar documentation. The output is labelled as an unvalidated research estimate; it does not model condensation, lateral moisture transport, binder gas or vent flow.
- Added regression checks for facet area, dry conduction energy closure, mobile-water-limited steam, and region aggregation. All 29 automated tests pass; the PySide window instantiates with the new tab.

The Level One model has not passed the analytic semi-infinite conduction, mesh/timestep refinement, Inspire Cast fixture, or experimental validation gates. See `level1_surface_mesh.md` and `validation_plan.md` before interpreting results.
