# Cavity-interface moisture-enrichment diagnostic

## What it reports

After a 3D result with a box, cylinder, or sphere cavity, the workbench can export one row per saved time and Cartesian interface-normal bin (`x_min`, `x_max`, `y_min`, `y_max`, `z_min`, `z_max`). Each sand/cavity voxel face is a sample patch. Starting at its first sand cell, the diagnostic follows a straight grid ray away from the interface and counts consecutive cells whose liquid-water fraction exceeds the configured initial mobile-water fraction by a user-selected amount. It reports interface patch area, area coverage, area-weighted mean thickness, median, positive-column median, 90th percentile, and maximum thickness. For box cavities, the six bins align with the six planar walls. For curved cavities, they group separate voxel-surface patches by Cartesian normal direction and are not physical wall surfaces.

The default threshold is an excess of `0.01 kg water/kg dry sand`, but the user chooses the value at export time. Thickness increments are whole grid cells, so the result depends on the configured mesh and cavity raster.

## Physical meaning and limits

This is a threshold-defined liquid-water enrichment band in the model field. It is useful for locating where simulated liquid inventory accumulates next to each cavity wall and how that region changes over saved time. It is not a thermodynamic front detector, a direct condensation rate, or proof that all excess liquid formed by local condensation. The solver begins from a uniform mobile-water fraction, omits spatial variation in initial sand moisture, and uses instantaneous local liquid/vapour equilibrium.

Each interface face at a voxel edge or corner is counted separately. Curved surfaces are stair-stepped; straight Cartesian rays can overstate thickness where the true surface normal is oblique. Face areas and thicknesses come from the uniform Cartesian grid; no cut-cell/CAD area correction, mesh-volume weighting, or sub-cell interpolation is applied. An optional prescribed cavity-pressure boundary can calculate signed interface exchange separately, but it does not change this enrichment calculation. The diagnostic does not estimate vented steam or predict cavity pressure.

The underlying 3D moisture solver remains experimental and unvalidated. Compare the reported band with measured moisture profiles and independent benchmark calculations before engineering use.
