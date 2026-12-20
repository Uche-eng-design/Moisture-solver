# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['foundry_workbench.py'],
    pathex=[],
    binaries=[('C:/Users/HP/AppData/Local/Programs/Python/Python314/DLLs/tcl86t.dll', '.'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/DLLs/tk86t.dll', '.')],
    datas=[('monarch_splash.png', '.'), ('foundry_app/evidence_pack.md', 'foundry_app'), ('foundry_app/docs/requirements_matrix.md', 'foundry_app/docs'), ('foundry_app/docs/inspire_cast_workflow.md', 'foundry_app/docs'), ('foundry_app/docs/material_property_sources.md', 'foundry_app/docs'), ('foundry_app/docs/moisture_model_1d.md', 'foundry_app/docs'), ('foundry_app/docs/moisture_model_3d.md', 'foundry_app/docs'), ('foundry_app/docs/moisture_layer_analysis.md', 'foundry_app/docs'), ('foundry_app/docs/moisture_validation_tool.md', 'foundry_app/docs'), ('foundry_app/docs/transient_vent_screen.md', 'foundry_app/docs'), ('foundry_app/docs/temperature_validation_tool.md', 'foundry_app/docs'), ('foundry_app/docs/validation_plan.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.35.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.36.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.37.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.38.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.39.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.40.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.41.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.42.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.43.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.44.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.45.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.46.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.47.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.48.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.49.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.50.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.52.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.53.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.54.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.55.md', 'foundry_app/docs'), ('C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/foundry_app/docs/release_notes_3.9.56.md', 'foundry_app/docs'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/tcl/tcl8.6', '_tcl_data'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/tcl/tk8.6', '_tk_data'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/tcl/tcl8', 'tcl8'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/tcl/dde1.4', 'dde1.4'), ('C:/Users/HP/AppData/Local/Programs/Python/Python314/tcl/reg1.3', 'reg1.3')],
    hiddenimports=['tkinter', '_tkinter'],
    hookspath=['C:/Users/HP/Documents/Codex/2026-11-16/i-x20/vent_efficiency_tracker/build_support/pyinstaller_hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='FoundryAnalysisWorkbench_V3.9.56',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
