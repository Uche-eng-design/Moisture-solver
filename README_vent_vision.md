The app uses a quasi-steady flow model, not a transient or CFD simulation. In simplified form, it compares the gas flow required during the pour with the flow the vents and sand can pass at the allowable back-pressure: Required flow = cavity fill rate + estimated gas generation rate
Efficiency = min(100%, flow capacity at allowable pressure ÷ required flow)

Here are the underlying assumptions, grouped by part of the model. They come from vent_efficiency_checker.py and vent_vision_pipeline.py.

Gas generation and temperature
* The pour has one average fill time and one constant metal fill rate: cavity volume divided by fill time.
* Binder and moisture are treated as uniformly distributed through the sand. Only an estimated “heated skin” contributes gas, with thickness 2 × √(sand diffusivity × fill time).
* The heated sand contains the stated moisture percentage, and all of that moisture is assumed to become steam.
* The combustible fraction of binder in the heated skin is assumed to become gas. The model does not calculate how much binder actually decomposes or how much remains as char or residue.
* Generated gas is spread evenly across the fill time. It does not model when or where gas is released during the pour.
* Gas temperature is estimated as a chosen fraction of the temperature rise from ambient to pouring temperature; it is treated as uniform and constant.
* The generated gas contains only steam and a generic binder gas with an assumed molar mass. Other gas species and chemical reactions are omitted.
* The initial cavity air is included in the gas mixture. The mixture is treated as ideal, at atmospheric pressure, with one average molecular weight and density.

Vent flow
* All vents share one cavity pressure and the same gas properties.
* Each vent is modeled as a straight, vertical, smooth, circular passage with fixed diameter and height.
* A single entrance/exit loss coefficient is used for all vents. Friction is estimated with standard smooth-pipe correlations for different Reynolds-number ranges.
* Flow is treated as incompressible: gas density is held constant along the vent. The model does not calculate choking or pressure-related gas expansion.
* Buoyancy is included through the density difference between ambient air and vent gas. Flow is zero if the modeled pressure plus buoyancy provides no outward driving force.
* The model calculates vent capacity at a pressure; it does not simulate pressure buildup over time or changes in the vent as the metal front advances.
* Flow through the sand
* Sand flow is modeled as steady, linear Darcy flow through a uniform permeability and a fixed path length.
* If permeability is supplied as an AFS number, it is converted to intrinsic permeability using an air-at-20°C reference.
* The exposed cavity area and sand path stay constant during the pour. The exposed-area fraction is a user-supplied simplification for the area the metal has not covered.
* If permeability is set to zero, the sand escape route is ignored.
* If cavity area is not provided, it is estimated from volume as though the cavity were cube-shaped. If sand path length is not provided, the estimate treats that cube-equivalent cavity as centered in the mould box.
* Allowable pressure and verdict
* Allowable back-pressure comes from a fixed hydrostatic metal head: metal density × gravity × vertical head, minus a fixed gating-loss pressure.
* The head is based on the difference between basin height and the cavity top. Metal density and gating loss do not change over the pour; when the loss is entered as zero or left unknown, that is an optimistic assumption.
* Efficiency is capped at 100%; extra capacity is not shown as efficiency above 100%.
* The resize hint scales all vent diameters together while leaving other conditions unchanged. It checks up to a 10× scale.
* Limits to keep in mind
* The code warns when vent Mach number exceeds 0.3 or allowable pressure exceeds 10% of atmospheric pressure, because the incompressible approximation becomes questionable. Required-pressure results above 30% of atmospheric pressure are beyond the model’s stated range.

A 100% result means the estimated gas load can be evacuated within the modeled pressure limit. It does not account for turbulence, bubble entrainment, local gas pockets, or other casting defects, so it cannot guarantee defect-free filling.

## Inspire Cast result import

Use **Import Cast results…** or the **Cast Data** tab to load CSV/TXT temperature
history or nodal tables exported from Inspire Cast or its postprocessor. The
importer accepts common long-form tables (time, temperature, optional node or
sensor, component, region and coordinates) and wide tables with a time column
and one or more temperature columns. Explicit units are converted to seconds,
degrees Celsius and millimetres where recognized. If temperature units are not
specified, values are assumed to be °C and the app shows that assumption.

Review the series, sample counts, time and temperature ranges, and import notes.
**Export normalized CSV…** writes a long-form table for later use. This is a
file-based data-review step. Imported temperature data do not currently alter
the vent-efficiency calculation or directly predict evaporation, condensation,
steam generation or vent flow. Binary solver files are not parsed. Verify that
the exported field belongs to the mould, uses the expected time interval, and
has correct units and component/node labels before using it downstream.

## Importing STEP models

Use **Import STEP…** in the GUI to read `.step` or `.stp` files. STEP geometry
inspection uses the installed FreeCAD Python/geometry kernel (FreeCAD 1.0 or
newer is recommended). The model's overall X/Y/Z bounds fill mould length,
width, and height in millimetres. Select the casting solid to fill cavity volume,
height, and surface area. Vertical cylindrical features are listed as possible
vent candidates and must be selected and reviewed before they are added.

The importer treats model Z as vertical. It cannot identify foundry roles from
geometry alone, so the selected solid, units, orientation, and proposed vent
features need review. Basin-top-to-cavity-bottom height is left for manual entry
because STEP geometry does not inherently label the basin reference.
