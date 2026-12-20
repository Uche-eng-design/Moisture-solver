# Release notes: 3.9.46-dev

## Changes

- Geometry workspace and OpenSCAD output support box, axis-aligned cylindrical, and spherical cavity shapes inside rectangular mould stock.
- Experimental 3D moisture solver rasterizes the chosen cavity using cell-centre inclusion. It accepts a shared interface-temperature history or six Cartesian-direction histories; six planar spatially mapped fields remain box-only.
- The moisture-enrichment diagnostic samples voxelized interface-face patches for box, cylinder, and sphere cavities. Curved-shape outputs use Cartesian orientation bins and disclose the straight-ray bias; the legacy Python function name and CSV fields remain available for compatibility.
- Geometry report shows analytic cavity volume; solver results use voxelized volume. Curved surfaces have stair-step full-cell boundaries without cut-cell correction.
- Requirements, validation gates, and release documentation now state these constraints and call for cavity-mask symmetry, empty-cavity rejection, volume-refinement, and boundary-mapping checks.

## Readiness

This is a development source release. The new cavity shapes have not been run in the application or checked with OpenSCAD, and the 3D moisture model has not passed numerical, Cast-data, or foundry-experiment validation. Inspire Cast full-field extraction remains dependent on a representative project and result fixture. Do not treat outputs as engineering predictions.
