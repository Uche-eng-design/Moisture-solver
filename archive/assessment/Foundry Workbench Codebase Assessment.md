# Foundry Workbench — Codebase Assessment

## Overall assessment

This is a substantial engineering prototype with unusually clear documentation about its assumptions. The code includes useful input checks, import safeguards, conservation bookkeeping, result sidecars, and a validation plan.

It is **not yet a validated engineering tool**. The main concern is that some results are displayed in decisive terms—such as vent capacity and factor of safety—even though important inputs remain fixed or simplified. A pass from the current model should be treated as a screening result, not evidence that a mould or vent design is safe.

This assessment is based on reading the source and documentation. The app and tests were not run as part of this review.

## Findings to address first

### 1. Vent results can show an optimistic safety margin

The Qt calculator fixes the gating-system pressure loss at zero and the gas loss coefficient at 1.5 (`foundry_app/qt_workbench.py`, around line 994). Zero loss increases the allowable back-pressure used in the calculation, which can make the reported margin look better than it should. The calculation layer supports a loss input, but the Qt form does not expose it. The result should make these fixed assumptions prominent, or let the user provide and review them.

### 2. The vent screen estimates cavity surface area from volume

When no area is supplied, the model uses the surface area of a cube with the same volume (`vent_vision_pipeline.py`, around line 157). That area is then used to estimate how much sand is heated and how much moisture and binder gas are released (around line 295). For an irregular or elongated cavity, this can misstate gas generation. The tool should label this as a cube-equivalent estimate and allow measured or geometry-derived area to be entered.

### 3. Conflicting Cast samples at the same time are silently discarded

When the selected history contains repeated timestamps, the Qt screen keeps the first row and drops the rest (`foundry_app/qt_workbench.py`, around line 920). If those rows came from different exports or contain different temperatures, the model can use a wrong boundary history without warning. The import audit can count duplicate history/time rows, but this selection path does not show that audit to the user. Conflicting duplicates should stop the run or require an explicit choice.

### 4. The 1D model can be slow for fine grids or high permeability

It uses an explicit timestep and may retry steps when vapour transport is too large. The preflight estimate helps, but estimates only the thermal stability limit and does not include transport retries (`foundry_app/moisture_solver_1d.py`, around line 137). A run can therefore take longer than the estimate suggests or hit its internal-step limit.

## Physics and integration limits

The moisture models contain significant simplifications that prevent interpreting their output as a physical prediction. They assume pure water vapour in the pores, local instantaneous liquid/vapour equilibrium, and Darcy transport. They omit dry-air mixture transport, liquid migration, capillary effects, bound-water release, and phase-change kinetics. The 3D model also uses a Cartesian grid; curved cavities are represented by cell-centre voxels, and cavity pressure must be supplied rather than solved as part of a coupled gas-and-vent model. The documentation correctly describes these models as unvalidated research prototypes.

Cast integration is file-based, not a direct native-result reader. The app imports CSV/TXT and generated HyperView CSV; it does not read H3D itself. The documented 2024.1 route is based on point sensors, while the 2025.1 full-field route requires a compatible H3D and HyperView. These routes have not been validated on a representative Cast project.

The Qt interface is still a partial migration. The main entry point uses PySide6, but the Tk interface and a separate Tk vent GUI remain in the project; geometry, heat-balance, AI-review, and solver-link panels are not all exposed in the current Qt screen. That creates a risk of features and fixes behaving differently across entry points.

## What is in good shape

- Vent inputs have defined screening ranges, including moisture and gas-temperature fraction, with validation in the calculation layer as well as the UI.
- The Qt vent result separates sand-path and vent-opening capacity and restores the safety-margin calculation.
- The 3D solver has a saved-field memory limit and rejects runs that exceed it.
- Cast importers check result type and data coverage in several workflows, and the project records assumptions and run settings.
- The validation plan identifies important missing checks instead of presenting bookkeeping closure as proof of physical accuracy.

## Test and release readiness

There are five test modules covering Cast API/export helpers, HyperView thermal import, moisture-layer calculations, timestep estimates, and vent input validation. Coverage is narrow relative to the application: there are no tests for the Qt workflows, the full 1D and 3D physical outputs against independent reference cases, or the vent factor-of-safety result under measured gating losses. The validation plan itself lists numerical, Cast integration, and experimental checks that remain pending.

## Verdict

The codebase is a useful research and screening workbench, with good transparency and several sensible safeguards. Before relying on its vent result for a design decision, expose or clearly label the fixed loss assumptions and replace the volume-derived cavity area where possible. Before relying on its moisture results, complete the independent numerical checks and instrumented-sand validation described in the validation plan.
