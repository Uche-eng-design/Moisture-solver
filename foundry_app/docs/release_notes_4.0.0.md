# Release 4.0.0 — guided PySide6 desktop flow

## What changed

- Replaced the primary Tkinter desktop entry point with a PySide6/Qt interface. The legacy Tk workbench remains in `foundry_workbench_tk_legacy.py` for reference.
- Ordered the main path as Cast temperature history → sand reference → moisture model → results. Vent capacity remains available as a separate task.
- Added a Cast CSV/TXT drop area, an adjustable 3D grid-detail slider, visible step completion, gated next-step actions, status feedback, and animated page transitions.
- Added a published Green-Sand reference fallback when no local Inspire Cast material library is found. The UI labels it as a published reference so it is not mistaken for a local Cast record or measured batch property.
- Updated the Windows build script to read the version from the Qt UI module and removed the old Tcl/Tk packaging assumptions.

## Scope boundary

This is a guided Qt front end for the core Cast import, sand-property review, 1D/3D moisture runs, results and vent-capacity calculation. It does not yet expose every advanced screen from the legacy workbench, including the full geometry editor, heat-balance tools, AI review, detailed Cast/HyperView mapping, and solver-link panels. Those capabilities remain in the source modules and legacy interface while their Qt workflows are migrated.

The Qt interface could not be launched in the current development interpreter because PySide6 is not installed there. Python syntax compilation is possible, but visual behavior, Windows drag-and-drop, packaged startup and GUI responsiveness still need a desktop launch check. The moisture models remain research estimates and are not physically validated.
