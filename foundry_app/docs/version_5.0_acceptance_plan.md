# Version 5.0 implementation and acceptance plan

This plan turns `vent_tool_notes.md` into staged work. A feature only advances when its data and numerical checks pass. Passing software checks does not validate the physical model.

## Starting point in the current application

- The Qt interface can import temperature CSV/TXT histories and lets the user select a boundary trace. This is not yet proof that the selected trace is the mould-side surface from Inspire Cast.
- The app reads sand density, specific heat and conductivity from a local Inspire Cast material XML when available. If it is absent, it uses a labelled published reference. These are material-library values, not measurements of the user's mould batch.
- A transient 1D moisture/heat model and an experimental 3D grid already exist. The validation plan says neither has passed physics validation. Their condensation and steam outputs remain exploratory.
- No representative Inspire Cast H3D export, Vezapp export, or CHA123 measurement set is available in this workspace. Do not claim those routes or predictions are validated until fixtures are supplied and checked.

## Stage 0 — make imported data auditable

1. Add fixture-based checks for supported Cast CSV/TXT formats: units, timestamps, duplicate or missing samples, node/element identity, component names, and coverage.
2. Make the import review screen show the source file, selected component/series, temperature range, time range, units and coverage warnings before enabling a run.
3. Investigate H3D access with an actual 2024.1 export. Confirm reader availability and whether the result is nodal or elemental. Do not advertise direct H3D import until a real file is read and its values are compared with Inspire Cast/HyperView.
4. Ask the foundry for a Vezapp export example. Map only fields present in the example; retain manual entry as the fallback and carry test date/batch identity through results.

**Pass condition:** a known fixture round-trips through import with expected values and clear provenance; invalid or ambiguous data is rejected or requires explicit user selection.

## Stage 1 — release a bounded Level 1 baseline

1. Use one transient conduction column per selected cavity boundary element/series, driven by its imported temperature history.
2. Use temperature-dependent Inspire Cast sand Cp/k tables where the source range covers the simulation. Show when the table is missing, falls back to a published estimate, or is held at an endpoint.
3. Represent evaporation with an explicit apparent-heat-capacity band and a user-visible mobile-water assumption. Do not treat total moisture as mobile water without saying so.
4. Export the time history and region totals for heat and estimated water release. Label the result as an estimate; Level 1 does not model condensation back into the sand.
5. Add a preflight estimate for the number of internal time steps and a clear warning/refusal when the run is beyond a configured budget.

**Numerical gate:** zero-moisture conduction agrees with the matching analytical solution; energy and water ledgers close to documented tolerances; grid and timestep refinement meet the release thresholds. A bookkeeping pass is not a physics-validation pass.

## Stage 2 — improve the moisture transport prototype

1. Add explicit liquid inventory, vapour inventory and partial pressure state per cell.
2. Check outward-only Darcy transport and conservation before enabling condensation.
3. Add condensation as a local mass sink and latent-heat source; report water evaporated, transported, condensed and reaching each outlet separately.
4. Add finite-rate phase exchange and bound-water effects only after data support their parameters. Keep equilibrium and mobile-water assumptions explicit meanwhile.

**Numerical gate:** manufactured mass/energy cases, accepted-step refinement, and no-clipping conservation checks pass. **Physics gate:** compare temperature and moisture observations independently; a temperature match alone does not validate steam flow.

## Stage 3 — 3D shell, after the columns are dependable

1. Extend column cells into a finite-volume shell around the cavity, preserving a surface-element/depth-layer mapping.
2. Add lateral heat flux first, then lateral vapour flux.
3. Detect thin gaps, overlap and self-intersecting offsets; cap or merge shells and report the geometry limitation.
4. Select shell thickness using thermal penetration estimates plus thickness-independence runs. Do not use the placeholder 50–100 mm ceiling as a validated constant.
5. Model the outer boundary resistance or explicit vents/free surfaces. Do not set a nearby shell face to ambient pressure unless that is the physical outlet.

**Gate:** manufactured geometry and flux-conservation cases pass; doubling shell thickness no longer changes reported cavity-side flux beyond the agreed tolerance.

## Stage 4 — claims, validation and release

- Confirm the 1978 Japanese paper, Li et al. full text, and other cited leads before using their equations or criteria.
- Compare against published thermocouple traces, then CHA123 and blind foundry cases when their measurement records are available. Keep calibration separate from blind validation.
- Keep steam generation/transport separate from porosity risk. Do not calculate or label porosity risk until the local pressure model, metallostatic comparison, vent boundary conditions and criterion are sourced and validated.
- Version 5.0 release notes must list completed gates, known gaps, solver settings and benchmark evidence. Until the data and physics gates pass, label all moisture/steam outputs “research estimate”.

## Immediate sequence

1. Obtain representative Inspire Cast temperature exports and a Vezapp sand-data export.
2. Add import fixtures and data provenance checks using those examples.
3. Profile the current 1D solver and implement a preflight runtime estimate before enabling long runs.
4. Implement and benchmark the Level 1 baseline, then decide whether Level 2 is ready to ship or must remain marked experimental.
5. Rebuild and launch-check the Windows executable after the gated changes.
