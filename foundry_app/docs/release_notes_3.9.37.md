# Release notes: 3.9.37-dev

## Changes

- Added a Cast Data action to import copied, delimited 2024.1 sensor/callout tables directly from the clipboard.
- Clipboard text uses the same header detection, unit normalization, numeric validation, and sample construction as CSV/TXT import; it does not use screen scraping or access Cast internals.
- Added a 25 MiB input limit and a clear error when copied text is empty or lacks recognizable time and temperature columns.
- Documented that this route has not been verified against an actual Cast callout-table copy; saved CSV/TXT import remains available.

## Readiness

This is a source development release, not a validated engineering product. The clipboard layout and 2025.1 filling-stage API still require confirmation in Inspire Cast. HyperView H3D extraction remains unverified on representative Cast output, and both moisture solvers remain unvalidated. See `validation_plan.md` for required gates. No executable is included.
