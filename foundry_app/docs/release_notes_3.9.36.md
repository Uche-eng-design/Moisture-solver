# Release notes: 3.9.36-dev

## Changes

- Cast 2025.1's generated run script now requests meshing, filling, and solidification. Filling is required for the pouring-time temperature data targeted by this workbench.
- The script checks for `ActiveStages.FILLING` or `ActiveStages.FILLING_ANALYSIS` and stops with a Cast-side instruction if neither enum is available.
- The Solver Links tab and integration matrix now state that the generated Cast run includes filling.
- The 3D moisture report and sidecar expose water and included-term energy bookkeeping tolerance status.
- Cavity boundary documentation states that the supplied pressure is water-vapour partial pressure; total pressure including air is not supported by the pure-steam model.

## Readiness

This remains a source development release. The filling-stage enum and generated script have not been run in Inspire Cast, and the H3D/HyperView route still needs a representative project. The 1D and 3D moisture models remain unvalidated research prototypes. Bookkeeping status is not physical validation. No executable is included; the available Python 3.14 installation currently fails the Tcl/Tk preflight required by the guarded PyInstaller build.
