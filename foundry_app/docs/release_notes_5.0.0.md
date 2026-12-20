# Release 5.0.0 — staged model workflow

## Included in this build

- The 1D moisture run estimates the minimum stable thermal step count before starting. It stops immediately when that lower-bound estimate exceeds the solver's configured step limit and asks before starting estimates above 50,000 steps.
- The warning explains that vapour-transport retries can add steps, so this is not a wall-clock prediction.
- The guided PySide6 workflow, Cast temperature CSV/TXT import, Inspire Cast material-library lookup, and experimental moisture tools remain available.
- The build contains `version_5.0_acceptance_plan.md`, which records the stages and acceptance gates for the wider Version 5 work.

## Limits

- The step-count estimate is a performance preflight, not a validation result or a faster solver.
- Inspire Cast H3D direct import has not been verified against a representative project. Use the documented CSV/TXT export route for now.
- Vezapp data import has not been verified; sand conditions still require manual input where the app requests them.
- The 1D and 3D moisture/steam outputs remain research estimates. Neither model has passed the physics-validation gates, and this release does not predict porosity risk.
- Full Level 1 regional per-element reporting and the coupled 3D sand-shell model remain work in progress, as listed in the acceptance plan.
