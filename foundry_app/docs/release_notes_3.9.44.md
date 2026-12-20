# Release notes: 3.9.44-dev

## Changes

- The Windows build accepts `-IncludeAI` to package the installed OpenAI and Anthropic SDKs and `-IncludePyFluent` to package installed PyFluent.
- The build checks that requested optional packages are importable in the selected Python environment and prints the corresponding requirements-file install command when absent.
- Build output states which optional modules were bundled and which credentials or external software/license remain necessary.

## Readiness

This makes optional integrations available in a frozen build when explicitly included. It does not verify PyInstaller hooks, launch a packaged binary, or establish provider connectivity or Fluent compatibility. The build was not run in this environment; the known Tcl/Tk initialization issue remains.
