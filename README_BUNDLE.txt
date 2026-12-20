Foundry Analysis Workbench 5.0.3 — PySide6 guided UI staged release
=====================================================

Included files
- foundry_workbench.py and foundry_app/qt_workbench.py — PySide6 desktop entry point with a guided Cast → sand → moisture → results path, plus a separate vent-capacity screen
- foundry_workbench_tk_legacy.py — retained legacy Tk workbench for reference; the current Qt screen does not yet expose all of its geometry, heat-balance, AI-review, validation and solver-link panels
- foundry_app/qt_workbench.py — drag-and-drop Cast CSV/TXT import, direct grid-detail slider, checkmarked steps, animated page transitions, gold hover arcs, and immediate visual status/toast feedback
- foundry_app/ — geometry validation, materials calculations, Cast API bridge, solver adapters, phase-change balance, fluid red flags, AI review and evidence notes
- foundry_app/cast_materials.py and ui.py — read-only local Cast sand-table import and rounded animated buttons
- foundry_app/solver_adapters.py — guarded prepared-case launch plus a case-path-bound PyFluent named-zone JSON export/apply workflow; no save, solve, case conversion, or physical validation
- AI Review tab can send a user-selected compact moisture summary (with limits and balance residuals) to the chosen provider; it does not automatically transmit full cell/time fields
- AI Review tab can append screening flags for user-supplied CFD metrics in JSON; it does not parse solver output or infer missing values
- Optional 3D cavity pressure CSV (`time_s,cavity_vapour_pressure_pa`) expects water-vapour partial pressure in Pa; total pressure including air is unsupported by the pure-steam pore-gas model. The prescribed boundary calculates signed sand/cavity Darcy exchange; it does not solve cavity pressure buildup or vent feedback
- The vent capacity screen reports that sand/cavity exchange separately when available; it does not use the exchange history to modify its demand estimate
- foundry_app/docs/moisture_model_3d.md and validation_plan.md — prescribed-pressure exchange equations, bookkeeping terms, and verification cases
- foundry_app/cast_api_bridge.py — 2024.1 HyperView Tcl exporter for a selected nodal `Mold Temperature` or `Temperature` result across the active subcase, including result-binding checks, node-pool/part identity and frame coverage; 2025.1 Cast run script writes a provenance manifest/H3D inventory; 2025+ HyperView Python exporter remains available
- foundry_app/hyperview_mapping.py — subcase-aware time-map template, guarded single-face mapping, and six spatial cavity-wall mapping onto global mould-grid coordinates; cavity mapping validates and loads the raw nodal field once for reuse across all six walls
- foundry_app/docs/inspire_cast_workflow.md — step-by-step Cast 2024.1 point-sensor and 2025.1 H3D acquisition instructions, required fields/CSV format, and the explicit full-field limits by Cast version
- foundry_app/docs/moisture_model_1d.md — 1D prototype equations, assumptions, closure checks and validation needs
- foundry_app/docs/moisture_model_3d.md — experimental 3D grid equations, user-selected exterior vapour boundaries, assumptions and validation needs
- 1D and 3D moisture exports include JSON sidecars with run settings and a Materials-tab provenance snapshot; the sidecar records whether those tab values match the actual run inputs
- Shared temperature-dependent sand Cp/k(T) CSV import drives integrated enthalpy and conduction in both the 1D and 3D moisture solvers; table rows/source persist in project settings and run outputs
- foundry_app/docs/transient_vent_screen.md — transient screening formula, interval alignment, and sand-to-cavity coupling limits
- foundry_app/docs/temperature_validation_tool.md — thermocouple CSV schema, point mapping, time interpolation, and residual metrics
- foundry_app/validation_compare.py — 1D/3D thermocouple comparison and per-sensor/aggregate metrics
- foundry_app/docs/requirements_matrix.md — requested-capability map, integration boundaries, and remaining work
- foundry_app/docs/validation_plan.md — staged Cast, numerical and experimental validation gates
- foundry_app/docs/fluent_boundary_profile.md — user-edited boundary JSON profile workflow, case-path guard, rollback behavior, and untested integration boundary
- foundry_app/docs/fluid_red_flags.md — supported CFD metric JSON keys, threshold definitions, and screening limits for AI review
- foundry_app/moisture_solver_1d.py / moisture_solver_3d.py — explicit heat/moisture prototypes retry Darcy steps without flux clipping; 3D additionally supports optional measured axis-aligned Kx/Ky/Kz with scalar isotropic fallback
- 1D and 3D models optionally read temperature_c,cp_j_kgk,conductivity_w_mk data and carry the piecewise Cp integral consistently through heat updates, phase equilibrium, and reported energy balance; exact table/source persist in projects and exports
- foundry_app/moisture_layers.py — contiguous liquid-water enrichment thickness and area coverage along voxelized cavity-interface rays; curved shapes are grouped by Cartesian orientation and report their ray-bias limits
- foundry_app/docs/moisture_layer_analysis.md — threshold definition, curved-interface orientation bins, and interpretation limits for the moisture diagnostic
- foundry_app/moisture_validation.py — dry-basis sample comparison, nearest-cell/time interpolation, mapped-cell provenance, and residual metrics
- foundry_app/docs/moisture_validation_tool.md — sample CSV schema, water-basis definitions and validation limits
- foundry_app/transient_vent_screen.py — capped capacity fractions, uncapped capacity-to-demand ratios/deficits, and optional per-interval quasi-steady back-pressure estimates when the legacy pressure curve can be reconstructed consistently; explicit upper-bound/coupling limitations
- foundry_app/docs/material_property_sources.md — alloy Cp references, validity limits, and source inconsistencies
- cast_results.py — generic CSV/TXT and frame-streamed generated HyperView nodal CSV import, explicit physical time-map reader, node/part-frame coverage and coordinate checks, part labels and normalized export, observed/expected-grid coverage audit, read-only run-folder inventory, Cast-template volume/six-wall sensor-grid writer, and coordinate-based six-wall history conversion
- Cast Data tab accepts copied delimited callout tables with recognizable time/temperature headings and can join either the current in-memory history or saved sensor-history tables to Cast's separate sensor-location file by IDs to attach XYZ; unmatched series are rejected. The HyperView 2024.1 Tcl exporter can request node-bound Mold Temperature or Temperature from an already available compatible H3D; it preserves node-pool identity and does not make H3D output available
- Material property derivation now applies the entered sand density, Cp, and conductivity to the 1D/3D moisture forms and density/Cp to the regional phase-change form
- Materials provenance records sand/binder system, grain D50 and shape method, compactibility/compaction, measured permeability test conditions, and clay/binder/moisture context. Free-text descriptors remain records only; the numeric permeability control explicitly applies m² or converts AFS permeability under the legacy dry-air 20 °C reference, with run-sidecar match tracking
- foundry_app/hyperview_mapping.py — guided plane selection and nodal-temperature mapping to the experimental 3D hot face
- foundry_app/geometry.py and step_geometry.py — analytic box/cylinder/sphere cavity geometry and OpenSCAD generation; advisory mould STEP envelope comparison across axis permutations and ranked ladle vertical-cylinder candidates; both require CAD review
- vent_efficiency_gui.py — retained vent/cast interface and legacy calculation
- supporting modules: vent_efficiency_checker.py, vent_vision_pipeline.py, step_geometry.py, claude_extract.py, cast_results.py
- README_FULL_APP.md — current scope and limits
- foundry_app/docs/release_notes_3.9.56.md — Cast data extraction updates, result-type selection, and Cast-version availability limits
- foundry_app/docs/release_notes_5.0.3.md — vent input domain checks and sand-flow contribution
- foundry_app/docs/release_notes_5.0.2.md — restored vent safety margin and pressure results
- foundry_app/docs/release_notes_5.0.1.md — vent calculation feedback fix and unchanged physics boundary
- foundry_app/docs/release_notes_5.0.0.md — staged release scope, preflight step estimate, and current feature boundary
- foundry_app/docs/version_5.0_acceptance_plan.md — staged implementation and validation gates
- foundry_app/docs/release_notes_3.9.53.md — Cast sand material loading and initial Start Here progress guide
- foundry_app/docs/release_notes_3.9.54.md — Start Here startup fix
- foundry_app/docs/release_notes_3.9.55.md and ui_ux_design_notes.md — novice UX refresh, palette, gold trace animation, and research basis
- tests/test_moisture_layers.py — targeted unittest coverage for box diagnostics, curved interface accounting, backwards compatibility, solver cavity masks, and input guards
- requirements.txt, requirements-ai.txt, requirements-solvers.txt, requirements-build.txt — runtime and separately installable optional packages
- build_windows.ps1 — guarded PyInstaller build script; accepts an explicit `-PythonExe` and derives the EXE name from `APP_VERSION`

Running from source
Use Python 3.10 or newer. Install the runtime packages listed in requirements.txt, then run:
    python foundry_workbench.py
Install requirements-ai.txt or requirements-solvers.txt only when those integrations are needed. Install requirements-build.txt to package a Windows executable; add `-IncludeAI` or `-IncludePyFluent` after installing the matching optional requirements to bundle those modules. STEP inspection requires FreeCAD; Cast API scripts run inside Inspire Cast. The experimental HyperView result script runs inside HyperView 2025+ and needs an explicitly mapped time unit.

The source ZIP does not include the Windows executable. The current desktop application is PySide6/Qt; the build script packages this entry point and does not require Tcl/Tk. Older release notes below describe the historical Tk versions. The HyperView 2024.1 exporter still generates a Tcl script because that is HyperView's automation interface; it is separate from the app's desktop UI. The Qt interface has not been launched in this environment because PySide6 is not installed in the active interpreter. See README_FULL_APP.md and foundry_app/docs/requirements_matrix.md for current scope and validation needs.

Version 3.9.53 also adds a low-pressure three-step progress guide on Start Here. It is a completion aid only; it does not use streaks, deadlines, or loss mechanics.

See foundry_app/docs/release_notes_5.0.3.md for the current release scope, foundry_app/docs/release_notes_4.0.0.md for the Qt UI changes, foundry_app/docs/release_notes_3.9.54.md for a historical Tk startup fix, and foundry_app/docs/ui_ux_design_notes.md for design rationale and sources.

