# Release notes: 3.9.35-dev

## Changes

- Clarified the 3D cavity boundary input as water-vapour partial pressure in Pa. Total pressure that includes dry air is unsupported by the pure-steam pore-gas model.
- Updated input errors, UI labels, run report text and 3D run metadata to state the pressure basis.
- Kept the existing CSV column name `cavity_vapour_pressure_pa` for compatibility with saved project data and prior exports.
- 3D run summaries now label whether water and included-term energy residuals are within the displayed bookkeeping tolerances; exported metadata preserves those tolerances and boolean checks. This is not physical validation.

## Readiness

This is a source development release, not a validated engineering solver. No Inspire Cast representative project/H3D export has been supplied, so the HyperView extraction workflow and field mapping remain unverified. The 1D and 3D moisture models have not passed the numerical or experimental gates listed in `validation_plan.md`. This release does not include an executable; build prerequisites and known runtime constraints are in `README_FULL_APP.md`.
