# Release notes: 3.9.38-dev

## Changes

- The sensor-history/location join can now use the current imported dataset, including a pasted clipboard table, or read history files from disk.
- Sensor IDs must still match the Cast location file; unmatched records stop the join instead of receiving guessed coordinates.
- Updated the documented 2024.1 workflow to cover direct clipboard import followed by in-memory ID-based location joining.

## Readiness

Clipboard parsing and joining have not been checked against an actual Cast 2024.1 table. Cast acquisition, the Cast 2025.1 filling-stage API, H3D/HyperView extraction, and both moisture models still need the verification gates in `validation_plan.md`. This is a source development release, not a validated engineering product.
