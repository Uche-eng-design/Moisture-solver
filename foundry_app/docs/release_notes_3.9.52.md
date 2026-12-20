# Release notes: 3.9.52-dev

## Cast acquisition changes

- Added a generated HyperView 2024.1 Tcl Query Control exporter for nodal Temperature across every simulation frame in the active subcase.
- Added node/component identity and coordinate stability checks across frames.
- Added a per-subcase result-type/component inventory alongside the Temperature CSV.
- Export headers match the workbench's existing raw HyperView-temperature importer, which still requires explicit time, temperature, and coordinate units.

## Readiness

The generator is covered by a source-level test and the app sources compile. It has not been executed in HyperView and has not been checked against a Cast 2024.1 H3D. The route requires a full-field, HyperView-readable H3D containing transient Temperature results; this does not establish that Cast 2024.1 writes one in the user's current configuration. It exports Temperature only, not every result type; inventory output lists other results exposed in the active subcase.
