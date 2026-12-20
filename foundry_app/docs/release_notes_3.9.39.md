# Release notes: 3.9.39-dev

## Changes

- The experimental HyperView exporter is now explicitly Temperature-only. The UI no longer invites users to choose a pressure, velocity, or other scalar field for a thermal boundary.
- New HyperView CSVs carry a `result_type=Temperature` tag on every row. The thermal-field importer rejects tagged exports that identify another result type or mix types.
- Legacy untagged HyperView CSVs remain importable as before; their physical field type is not independently verified by the file format and must be confirmed in HyperView.

## Readiness

This guard prevents the app's own export route from labelling arbitrary selected scalar fields as thermal data. It does not prove that HyperView's Temperature contour is the mould temperature, that H3D loading is compatible, that units and frame times are correct, or that the extraction covers the intended mould nodes. Those checks still require the user's Cast/H3D fixture and are listed in `validation_plan.md`. Neither moisture solver is experimentally validated.
