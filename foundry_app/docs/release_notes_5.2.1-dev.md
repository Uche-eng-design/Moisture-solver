# 5.2.1 development — visible STEP inspection

- Added a Geometry & STEP page to the PySide6 desktop app, reachable from the sidebar and Start Here.
- Added an asynchronous FreeCAD-backed `.step` / `.stp` inspection workflow that reports overall bounds, volume, surface area, separate solids, and vertical-cylinder candidates.
- Checks for FreeCAD in the background when the user imports a file and surfaces import errors in the app.
- Clarified that STEP measurements are not automatic mould/ladle identification, unit validation, CAD registration, or solver geometry.

The STEP validation gate in `validation_plan.md` remains open. Verify axis orientation, units, multiple-solid handling, and known-shape measurements on representative STEP fixtures before engineering use.
