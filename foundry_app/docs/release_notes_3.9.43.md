# Release notes: 3.9.43-dev

## Changes

- `requirements.txt` now contains only runtime dependencies. Optional provider SDKs remain in `requirements-ai.txt`, PyFluent remains in `requirements-solvers.txt`, and PyInstaller moved into `requirements-build.txt`.
- The Windows packaging script checks for both Tcl/Tk initialization and PyInstaller before building, and prints the specific dependency-install command when PyInstaller is missing.
- The legacy V1.0 README now points readers to the current full-workbench build instructions instead of promising that the current builder creates the old executable.

## Readiness

This clarifies install boundaries but does not demonstrate that the app starts or builds on the user's machine. The currently inspected Python environment could not initialize Tcl/Tk, and no executable was built. Optional AI/solver routes still require their own software, accounts, licenses, and case fixtures.
