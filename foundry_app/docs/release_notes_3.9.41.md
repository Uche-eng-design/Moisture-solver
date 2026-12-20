# Release notes: 3.9.41-dev

## Changes

- The generated Inspire Cast 2025.1 run script now inventories available `ActiveStages` names before constructing the requested meshing/filling/solidification route.
- It accepts only the explicitly recognized filling-stage names `FILLING` and `FILLING_ANALYSIS`, checks all required stages exist, records the actual selected stage name in the run manifest, and stops before launch with the available filling-like names when the API differs.

## Readiness

This is a preflight and diagnostic improvement, not proof that the stage names or asynchronous run flow work in a particular Inspire Cast build. Run the script only in the intended Cast installation and validate that the resulting analysis includes pouring-time temperature frames and the expected H3D outputs. See `inspire_cast_workflow.md` and `validation_plan.md`.
