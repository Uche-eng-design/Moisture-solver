"""Optional external CFD integrations with explicit availability checks.

These adapters do not convert a Fluent solution into an OpenFOAM solution.
They launch each solver against its own prepared case after a human has
verified the geometry, boundary labels, units, and model settings.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Sequence


@dataclass(frozen=True)
class AdapterStatus:
    name: str
    available: bool
    executable: str | None
    detail: str


def fluent_status() -> AdapterStatus:
    executable = shutil.which("fluent") or shutil.which("fluent.exe")
    try:
        has_pyfluent = importlib.util.find_spec("ansys.fluent.core") is not None
    except ModuleNotFoundError:
        has_pyfluent = False
    if executable:
        return AdapterStatus("ANSYS Fluent", True, executable, "Fluent executable found; verify license and version compatibility before launch.")
    if has_pyfluent:
        return AdapterStatus("ANSYS Fluent", False, None, "PyFluent is installed, but no Fluent executable was found.")
    return AdapterStatus("ANSYS Fluent", False, None, "Fluent and PyFluent were not detected. A valid installation/license and prepared case are required.")


def openfoam_status() -> AdapterStatus:
    executable = shutil.which("foamRun") or shutil.which("simpleFoam") or shutil.which("foamRun.exe")
    if executable:
        return AdapterStatus("OpenFOAM", True, executable, "OpenFOAM executable found; verify the selected solver and case configuration.")
    return AdapterStatus("OpenFOAM", False, None, "OpenFOAM was not detected in PATH.")


def launch_fluent_case(case_file: str | Path):
    """Launch a supplied prepared case through PyFluent, without rewriting it."""
    status = fluent_status()
    path = Path(case_file).expanduser().resolve()
    if not status.available:
        raise RuntimeError(status.detail)
    if not path.is_file() or path.suffix.lower() not in {".cas", ".h5", ".cas.h5"}:
        raise ValueError("Select an existing Fluent case file (.cas/.cas.h5); automatic model conversion is not supported.")
    try:
        import ansys.fluent.core as pyfluent
    except ImportError as exc:
        raise RuntimeError("Install a PyFluent release compatible with the local Fluent version to use this adapter.") from exc
    session = pyfluent.launch_fluent(mode=pyfluent.FluentMode.SOLVER)
    session.settings.file.read(file_name=str(path), file_type="case")
    return session


def export_fluent_boundary_profile(session, destination: str | Path, *, case_file_path: str | Path) -> Path:
    """Export current named Fluent boundary-zone states as an editable JSON template.

    Uses PyFluent's named-object settings API. This captures the current case
    state; it does not assign engineering values or start a solve.
    """
    boundary_conditions = session.settings.setup.boundary_conditions
    zone_rows = []
    for boundary_type in boundary_conditions.child_names:
        collection = getattr(boundary_conditions, boundary_type)
        get_names = getattr(collection, "get_object_names", None)
        if not callable(get_names):
            continue
        for zone_name in get_names():
            zone = collection[zone_name]
            zone_rows.append({
                "boundary_type": boundary_type,
                "zone_name": zone_name,
                "state": zone.get_state(),
            })
    if not zone_rows:
        raise RuntimeError("PyFluent did not expose any named boundary zones for this loaded case.")
    source_case = Path(case_file_path).expanduser().resolve()
    source_stat = source_case.stat()
    profile = {
        "schema": "foundry-fluent-boundary-profile/1",
        "case_file": {"path": str(source_case), "size_bytes": source_stat.st_size,
                       "modified_time_ns": source_stat.st_mtime_ns},
        "note": "Edit only the settings needed for this case; verify units and zone meaning in Fluent before applying. This is not a validated casting template.",
        "zones": zone_rows,
    }
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(profile, indent=2, allow_nan=False), encoding="utf-8")
    return target


def apply_fluent_boundary_profile(
    session, profile_path: str | Path, *, expected_case_file_path: str | Path
) -> list[dict[str, object]]:
    """Apply user-edited states to explicitly named existing Fluent zones.

    On an API error, previously changed zones are restored in reverse order.
    The function never changes zone types, reads arbitrary Python, saves the
    case, initializes, or runs the solver.
    """
    try:
        profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read Fluent boundary profile: {exc}") from exc
    if not isinstance(profile, dict) or profile.get("schema") != "foundry-fluent-boundary-profile/1":
        raise ValueError("Unsupported Fluent boundary-profile schema.")
    case_record = profile.get("case_file")
    expected_case = Path(expected_case_file_path).expanduser().resolve()
    try:
        expected_stat = expected_case.stat()
    except OSError as exc:
        raise ValueError(f"Could not verify the loaded Fluent case file: {exc}") from exc
    if (not isinstance(case_record, dict) or not isinstance(case_record.get("path"), str) or
            str(Path(case_record["path"]).expanduser().resolve()).casefold() != str(expected_case).casefold() or
            case_record.get("size_bytes") != expected_stat.st_size or
            case_record.get("modified_time_ns") != expected_stat.st_mtime_ns):
        raise ValueError("This profile was exported from a different or modified case file. Export a fresh template from the currently loaded case before applying settings.")
    zones = profile.get("zones")
    if not isinstance(zones, list) or not zones:
        raise ValueError("Boundary profile must contain a non-empty zones list.")
    boundary_conditions = session.settings.setup.boundary_conditions
    available_types = set(boundary_conditions.child_names)
    prepared = []
    seen = set()
    for index, row in enumerate(zones):
        if not isinstance(row, dict):
            raise ValueError(f"Zone entry {index + 1} must be an object.")
        boundary_type = row.get("boundary_type")
        zone_name = row.get("zone_name")
        state = row.get("state")
        if not isinstance(boundary_type, str) or boundary_type not in available_types:
            raise ValueError(f"Zone entry {index + 1} has an unavailable boundary type: {boundary_type!r}.")
        if not isinstance(zone_name, str) or not zone_name.strip() or not isinstance(state, dict) or not state:
            raise ValueError(f"Zone entry {index + 1} needs a zone name and non-empty state object.")
        key = (boundary_type, zone_name)
        if key in seen:
            raise ValueError(f"Boundary zone {boundary_type}/{zone_name} is repeated.")
        seen.add(key)
        collection = getattr(boundary_conditions, boundary_type)
        names = collection.get_object_names()
        if zone_name not in names:
            raise ValueError(f"Boundary zone {zone_name!r} of type {boundary_type!r} is not present in the loaded case.")
        prepared.append((boundary_type, zone_name, collection[zone_name], state))

    changed = []
    try:
        for boundary_type, zone_name, zone, new_state in prepared:
            old_state = zone.get_state()
            changed.append((boundary_type, zone_name, zone, old_state))
            zone.set_state(new_state)
    except Exception as exc:
        rollback_errors = []
        for boundary_type, zone_name, zone, old_state in reversed(changed):
            try:
                zone.set_state(old_state)
            except Exception as rollback_exc:
                rollback_errors.append(f"{boundary_type}/{zone_name}: {rollback_exc}")
        detail = f" Fluent rollback errors: {'; '.join(rollback_errors)}" if rollback_errors else ""
        raise RuntimeError(f"Could not apply the boundary profile; attempted to restore prior states.{detail}") from exc
    return [{"boundary_type": boundary_type, "zone_name": zone_name,
             "updated_top_level_settings": sorted(state)}
            for boundary_type, zone_name, _zone, state in prepared]


def launch_openfoam_case(case_dir: str | Path, command: Sequence[str] | None = None) -> subprocess.Popen:
    """Run an explicitly supplied OpenFOAM command in a prepared case folder."""
    status = openfoam_status()
    path = Path(case_dir).expanduser().resolve()
    if not status.available:
        raise RuntimeError(status.detail)
    if not path.is_dir() or not (path / "system").is_dir() or not (path / "constant").is_dir():
        raise ValueError("OpenFOAM case must contain system/ and constant/ directories.")
    args = list(command) if command else [status.executable]
    if not args or shutil.which(args[0]) is None:
        raise ValueError("Provide a solver command available in the configured OpenFOAM environment.")
    return subprocess.Popen(args, cwd=str(path))


def discover_inspire_cast() -> AdapterStatus:
    """Find common Windows install folders; this does not prove API access."""
    roots = [os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")]
    matches = []
    for root in roots:
        base = Path(root) / "Altair"
        if base.is_dir():
            matches.extend(str(p) for p in base.glob("**/InspireCast.exe"))
            matches.extend(str(p) for p in base.glob("**/Inspire Cast.exe"))
    if matches:
        return AdapterStatus("Inspire Cast", True, matches[0], "Cast executable found. Run API scripts from the matching Cast Python environment.")
    return AdapterStatus("Inspire Cast", False, None, "Inspire Cast executable was not found in standard Altair install paths.")
