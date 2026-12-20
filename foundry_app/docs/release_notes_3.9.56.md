# Release notes - 3.9.56 development update

## Cast data acquisition

- The 2024.1 HyperView Tcl exporter now defaults to the mould-side `Mold Temperature` result and can request `Temperature` when explicitly selected. It checks result availability and requires node binding before export.
- Exported nodal identity includes node pool and component identity so repeated local node IDs are not merged. The CSV retains the actual result type and active subcase label.
- The 2025+ HyperView Python exporter and Cast Data import/mapping flows accept either one `Mold Temperature` dataset or one `Temperature` dataset. Other result types and mixed thermal result labels are rejected.
- `README_FULL_APP.md` now gives a short Cast acquisition overview. `foundry_app/docs/inspire_cast_workflow.md` gives detailed steps, required fields and CSV/time-map columns, saved-frame controls, verification checks, and the known difference between documented Cast 2024.1 and 2025.1 output paths.
- Cast 2024.1 remains point-sensor-first. Its official help reviewed here does not document the all-part H3D preference or a bulk full-field CSV export. The Tcl exporter only works if a compatible nodal H3D is already available.
- Cast 2025.1 documents a Python run API and an all-part H3D preference. The workbench inventories those files and uses HyperView to extract values; it does not read H3D directly. Actual Cast/HyperView compatibility still requires a representative project and result file.

## Verification

- Python compilation succeeded for the workbench, Cast parser, and HyperView adapter modules.
- The local unit suite passed: 12 tests.
- The generated exporter has not been executed inside Inspire Cast or HyperView. Its end-to-end compatibility and field/time coverage remain to be confirmed against a real run.
