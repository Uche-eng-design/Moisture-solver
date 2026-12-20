# Release notes: 3.9.48-dev

## Changes

- Fixed startup `NameError` in the 1D moisture tab by importing the shared background color constant from the original GUI module.
- Updated the displayed application version to 3.9.48.

## Readiness

The user reported the 3.9.47 EXE traceback; the missing import is corrected in this release. Five targeted moisture-layer tests pass and source compilation succeeds. The Windows executable was rebuilt with Tcl/Tk libraries and data bundled manually because the build sandbox blocks Tcl's native preflight. Please confirm the 3.9.48 GUI opens and navigate its tabs. Inspire Cast data extraction and physical model accuracy still require representative results and validation; no Cast fixture was available for this build.
