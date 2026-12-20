param(
    [string]$PythonExe = 'python',
    [switch]$IncludeAI,
    [switch]$IncludePyFluent
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $scriptDir
try {
    $pythonCommand = Get-Command $PythonExe -ErrorAction Stop
    $pythonPath = $pythonCommand.Source
    $pythonVersion = & $pythonPath -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($LASTEXITCODE -ne 0) {
        throw "Could not query the selected Python version: $pythonPath."
    }
    if ([version]$pythonVersion -lt [version]'3.10') {
        throw "Foundry Analysis Workbench requires Python 3.10 or newer for the standalone build. Selected interpreter: $pythonPath (version $pythonVersion)."
    }
    & $pythonPath -c "import PySide6; from PySide6.QtWidgets import QApplication"
    if ($LASTEXITCODE -ne 0) {
        throw "PySide6 Essentials is not installed for '$pythonPath'. Install the app requirements with: $pythonPath -m pip install -r requirements.txt"
    }
    & $pythonPath -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller is not available in '$pythonPath'. Install it with: $pythonPath -m pip install -r requirements-build.txt"
    }
    if ($IncludeAI) {
        & $pythonPath -c "import openai, anthropic"
        if ($LASTEXITCODE -ne 0) {
            throw "AI SDKs are missing from '$pythonPath'. Install them with: $pythonPath -m pip install -r requirements-ai.txt"
        }
    }
    if ($IncludePyFluent) {
        & $pythonPath -c "import ansys.fluent.core"
        if ($LASTEXITCODE -ne 0) {
            throw "PyFluent is missing from '$pythonPath'. Install it with: $pythonPath -m pip install -r requirements-solvers.txt"
        }
    }

    $sourceText = Get-Content 'foundry_app/qt_workbench.py' -Raw
    if ($sourceText -notmatch 'APP_VERSION\s*=\s*"([^"]+)"') {
        throw 'Could not determine APP_VERSION from foundry_app/qt_workbench.py.'
    }
    $appVersion = $Matches[1] -replace '-dev$', ''
    $exeName = "FoundryAnalysisWorkbench_V$appVersion"

    $pyinstallerArgs = @(
        '--noconfirm', '--clean', '--onefile', '--windowed',
        '--name', $exeName,
        '--add-data', 'foundry_app/evidence_pack.md;foundry_app',
        '--add-data', 'foundry_app/docs/requirements_matrix.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/inspire_cast_workflow.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/material_property_sources.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/moisture_model_1d.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/moisture_model_3d.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/moisture_layer_analysis.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/moisture_validation_tool.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/transient_vent_screen.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/temperature_validation_tool.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/validation_plan.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/version_5.0_acceptance_plan.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/level1_surface_mesh.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/regional_vent_distribution.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/integrated_transport_and_gas_fields.md;foundry_app/docs',
        '--add-data', 'foundry_app/docs/unstructured_transport.md;foundry_app/docs'
    )
    foreach ($releaseNote in (Get-ChildItem 'foundry_app/docs/release_notes_*.md' | Sort-Object Name)) {
        $pyinstallerArgs += @('--add-data', "$($releaseNote.FullName);foundry_app/docs")
    }
    # Let PyInstaller's maintained package hooks collect runtime binaries and
    # data. --collect-all also pulled NumPy/SciPy test suites and unrelated
    # optional integrations into the one-file build.
    if ($IncludeAI) {
        $pyinstallerArgs += @('--collect-all', 'openai', '--collect-all', 'anthropic')
    }
    if ($IncludePyFluent) {
        $pyinstallerArgs += @('--collect-all', 'ansys.fluent.core')
    }
    $pyinstallerArgs += 'foundry_workbench.py'

    & $pythonPath -m PyInstaller @pyinstallerArgs
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    Write-Host "Build output: dist\$exeName.exe"
    Write-Host "Built with: $pythonPath"
    if ($IncludeAI) { Write-Host 'AI SDKs bundled; provider credentials must be supplied through the environment at runtime.' }
    if ($IncludePyFluent) { Write-Host 'PyFluent bundled; a compatible external Fluent installation and license are still required.' }
    Write-Host 'The desktop interface uses PySide6/Qt; no Tcl/Tk runtime is required.'
    Write-Host 'STEP import still uses an installed FreeCAD runtime.'
    Write-Host 'Cast API scripts must run inside the matching Inspire Cast installation.'
    Write-Host 'OpenFOAM and AI provider credentials remain external runtime dependencies.'
}
finally {
    Pop-Location
}
