# Foundry Workbench 5.2.3 (development)

- STEP inspection results can now be applied to the vent calculator. The overall model envelope fills mould length, width and height. A user-selected solid fills cavity volume, its Z bounding height, and its full surface area as the cavity-to-sand area estimate.
- The vent calculator includes a direct route to STEP import. The calculation report records whether geometry was manually entered or applied from STEP. Recalculating invalidated results remains required after any input change.
- Solid selection and mapping remain explicit because a STEP assembly can contain mould stock, casting, cores, gating and risers. Axis orientation, units and whether the selected solid's entire area is relevant must be checked by the user.
- STEP import does not create the mesh and temperature mapping needed by Level One or prove a realistic irregular-cavity raster for the experimental 3D model.
