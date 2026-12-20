# Release notes: 3.9.42-dev

## Changes

- The HyperView mapper can now isolate one component in a multi-part nodal export by its component ID, pool, and name, then perform the plane/grid mapping on that component's nodes only.
- The UI lists the component identities in the selected subcase and requires the user to confirm which one is the mould. Exports without component identity metadata require manual confirmation that the selected result contains only the intended mould nodes.
- The selected component identity is retained in mapping notes and run metadata; missing selected-part frames and inconsistent node coverage are rejected.

## Readiness

Part identity does not establish physical material identity. The user must verify mould versus casting in HyperView. The mapping still assumes Cast and workbench coordinates share origin, axis directions, and units; it does not register CAD or mesh topology. Validate component filtering with a manufactured multi-part fixture before using a real Cast export.
