# Foundry Analysis Workbench

A PySide6 desktop workbench for casting heat, moisture and vent analysis. The solvers are experimental and require independent validation before production use.

## Start here

- [Application guide](README_FULL_APP.md)
- [Numerical methods and volume meshes](foundry_app/docs/unstructured_transport.md)
- [Validation plan](foundry_app/docs/validation_plan.md)
- [Project report and sources](reports/)

## Run from source

Use Python 3.10 or newer on Windows. Install `requirements.txt`, then run `python foundry_workbench.py`. For a Windows executable, install `requirements-build.txt` and run `./build_windows.ps1`. Optional solver and AI dependencies are listed in their respective requirements files. STEP inspection requires FreeCAD. Cast integration requires a matching Inspire Cast installation.

## Repository layout

- `foundry_app/` contains the interface, numerical models and technical guides.
- `tests/` contains automated tests. Run `python -m unittest discover -s tests -q`.
- `reports/` contains the project report, its text and figures.
- `archive/source-snapshots/` preserves historical source bundles.
- `archive/build-specs/` preserves historical PyInstaller specifications.
- `archive/assessment/` contains earlier research and codebase assessments.
- `archive/compiled-builds.json` inventories the original Windows executables. Compiled builds are kept as release assets to avoid bloating Git history.

The volume mesh workflow uses Gmsh 2.2 ASCII tetrahedra. Richards liquid transport is sequentially coupled to phase change. Liquid heat advection and spatial dry-air/binder transport remain unimplemented in that workflow.
