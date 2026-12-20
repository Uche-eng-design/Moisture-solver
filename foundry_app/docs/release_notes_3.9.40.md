# Release notes: 3.9.40-dev

## Changes

- The HyperView exporter is Temperature-only and tags every generated CSV row as `result_type=Temperature`.
- The Cast Data raw HyperView importer and both moisture mappers reject tagged non-temperature or mixed-type CSVs.
- The UI requires explicit confirmation in HyperView before it accepts a legacy untagged CSV as temperature data.

## Readiness

The type guard prevents tagged pressure/velocity fields from silently entering thermal workflows. It does not prove that a Temperature result belongs to the mould, that an H3D is loaded correctly, that units/time are mapped correctly, or that the selected nodes cover the required domain. Legacy files rely on user confirmation. Cast/H3D compatibility and both moisture models still need the gates in `validation_plan.md`; this is a development release, not a validated engineering product.
