# Vent Efficiency Tracker 1.0.0

## Release scope

V1.0 combines the existing vent-efficiency estimate with a reviewable, file-based Inspire Cast temperature-data workflow. It is intended for engineering screening and data preparation, not as a validated casting solver.

### Included

- Existing vent and sand evacuation-capacity estimate, with the input assumptions documented in `README_vent_vision.md`.
- STEP model inspection to prefill mould/cavity dimensions and suggest possible cylindrical vent features. All inferred geometry values require user review.
- CSV/TXT import of common Cast point-sensor histories and nodal-temperature tables.
- Temperature-unit conversion when CSV headers state Kelvin; missing temperature units are flagged and interpreted as Celsius. Time is normalized to seconds and coordinates to millimetres when units are stated.
- History counts, coverage ranges, and an interactive temperature-versus-time plot for the selected series.
- Normalized long-form CSV export, versioned project save/open, and JSON calculation-report export.
- Windows PyInstaller build script.

## Important calculation boundary

The existing vent check uses a quasi-steady model. Its gas-generation input is a heated-skin estimate. Imported Cast temperature histories are **not** used by that vent calculation, and V1.0 does not calculate local evaporation, condensation, pressure-driven steam migration, or steam generation rates.

Temperature histories alone are not sufficient to recover local steam generation. A spatial moisture model also needs usable mesh/volume connectivity or clearly defined regions, a casting-side heat-flux boundary or coupled energy balance, moisture and thermal properties for the actual sand, gas-flow/permeability and vent boundary conditions, and validation measurements. The current file importer deliberately keeps Cast data separate from the vent pass/fail result until those inputs and equations have been implemented and checked against a real run and measurements.

## Inspire Cast integration

V1.0 uses files exported from Inspire Cast or its postprocessor; it does not control or launch Inspire Cast. For 2024.1, use point sensor histories or a text/CSV result table. For 2025.1, the Cast Python API can launch thermal runs, but this release does not invoke that API or parse H3D directly. Convert results to a documented CSV/TXT table before import.

The parser expects a header row with time and temperature columns. Optional columns can include sensor/node ID, component/part, region/set, and X/Y/Z coordinates. Wide tables with multiple temperature columns are also supported. Review unit assumptions and component labels after import.

## Run from source

1. Install Python 3.10 or newer, then install `requirements.txt`.
2. Run `python vent_efficiency_gui.py` from this directory.
3. FreeCAD is optional for ordinary vent calculations and Cast CSV/TXT import. STEP geometry inspection requires an installed FreeCAD Python runtime.

## Build the Windows executable

This V1.0 document records the historical vent-tracker release. The current `build_windows.ps1` builds the PySide6 Foundry Analysis Workbench from `foundry_workbench.py`, not this legacy V1.0 entry point. For the current build, install `requirements-build.txt` and follow the Build section in `README_FULL_APP.md`. A source ZIP does not include an executable; the Qt build requires PySide6 and PyInstaller.

## Saved formats

- `.ventproj`: version 1 JSON document containing the editable input values, vent groups, and Cast source-file paths. Source result files are not embedded; re-import them to inspect histories after reopening.
- Calculation report `.json`: versioned report containing calculation inputs, output metrics, vent groups, time, and stated model limits.
- Normalized Cast `.csv`: long-form time/temperature samples with source and available node/sensor/component/region/coordinate metadata.
