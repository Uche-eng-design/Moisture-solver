# Release notes: 3.9.45-dev

## Changes

- The standalone application and Windows builder now state and check Python 3.10 or newer before Tcl/Tk and PyInstaller checks.

## Readiness

This catches unsupported interpreters early; it does not verify startup or the frozen executable. The current environment's Python/Tcl combination still needs repair before a Windows build can be produced.
