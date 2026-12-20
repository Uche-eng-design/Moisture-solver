# 5.2.2 development — STEP import startup check

- Moved FreeCAD discovery out of window construction and into the background STEP import worker, keeping startup independent of the CAD installation scan.
- Added a visible Geometry & STEP entry from the Start Here page and the sidebar, with overall geometry and solid/cylinder measurements after import.
- Preserves the limits: STEP inspection does not select the intended mould/ladle solid, determine units, or create solver geometry.
