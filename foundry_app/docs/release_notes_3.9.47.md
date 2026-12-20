# Release notes: 3.9.47-dev

## Changes

- Generalized the moisture-enrichment post-processor from six planar box walls to sand/cavity face patches in box, cylinder, and sphere voxel masks.
- The diagnostic follows contiguous thresholded liquid enrichment along Cartesian rays, reports per-orientation interface area and coverage, and labels curved-shape output as orientation bins rather than physical walls.
- Retained the previous Python function alias and legacy CSV fields so existing scripts can continue to read box-cavity output.
- Fixed startup `NameError` in the 1D moisture tab by importing the shared background color constant from the original GUI module.
- Added validation requirements for hand-counted box results, unique interface-patch accounting, orientation bins, and the known curved-surface ray bias.

## Readiness

Five targeted synthetic tests pass, including hand-counted box enrichment, curved-interface face accounting, legacy API compatibility, invalid-input rejection, and short solver mask-generation runs for box/cylinder/sphere shapes. Source compilation and workbench imports also succeed. The user launch exposed a `NameError` in moisture-tab construction (`BG` was not imported); this fix is included in the refreshed source and executable. The prior one-file EXE archive contained `_tkinter`, Tcl/Tk DLLs, and Tcl/Tk script trees. The rebuilt app still needs a user-side startup check. No Inspire Cast project/result fixture was available, so Cast extraction and physical accuracy remain unvalidated. Curved-shape ray depth can overstate physical normal depth at oblique interfaces; outputs are not engineering predictions.
