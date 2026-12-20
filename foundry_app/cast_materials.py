"""Read-only access to sand thermal properties shipped with Inspire Cast."""
from __future__ import annotations

import glob
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path


_PREFERRED = ("Green-Sand", "Silica-Sand", "Furan-Sand")


def discover_cast_material_libraries() -> list[Path]:
    """Find local Inspire Cast material databases without changing vendor files."""
    candidates: list[Path] = []
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
        if root:
            candidates.extend(Path(p) for p in glob.glob(
                os.path.join(root, "Altair", "*", "InspireCast*", "hwx", "plugins", "freedom", "profiles", "cast", "config", "materials.xml")
            ))
    known = Path(r"C:\Program Files\Altair\2024.1\InspireCast2024.1\hwx\plugins\freedom\profiles\cast\config\materials.xml")
    candidates.append(known)
    unique = {str(p): p for p in candidates if p.is_file()}
    def version_key(path: Path):
        matches = re.findall(r"(?<!\d)(20\d{2})(?:\.(\d+))?", str(path))
        return tuple((int(year), int(minor or 0)) for year, minor in matches)[-1] if matches else (0, 0)
    return sorted(unique.values(), key=lambda p: (version_key(p), str(p)), reverse=True)


def _table(material: ET.Element, key: str) -> tuple[tuple[float, float], ...]:
    node = material.find(f"./propTable[@id='{key}']")
    if node is None:
        return ()
    rows = []
    for row in node.findall("./row"):
        try:
            rows.append((float(row.attrib["c1"]), float(row.attrib["c2"])))
        except (KeyError, ValueError):
            continue
    return tuple(sorted(rows))


def read_cast_sand_materials(path: str | Path | None = None) -> dict[str, dict]:
    """Return database records, preserving Cast's temperatures in Celsius."""
    if path is None:
        found = discover_cast_material_libraries()
        if not found:
            return {}
        path = found[0]
    source = Path(path)
    root = ET.parse(source).getroot()
    records = {}
    for material in root.findall(".//Material"):
        name = material.get("id", "")
        if name not in _PREFERRED:
            continue
        raw = {key: _table(material, key) for key in ("Density", "Specific_heat", "Conductivity")}
        records[name] = {
            "name": name,
            "density_kg_m3": tuple((t - 273.15, v) for t, v in raw["Density"]),
            "specific_heat_j_kgk": tuple((t - 273.15, v) for t, v in raw["Specific_heat"]),
            "conductivity_w_mk": tuple((t - 273.15, v) for t, v in raw["Conductivity"]),
            "source_path": str(source),
        }
    return records


def interpolate(rows: tuple[tuple[float, float], ...], temperature_c: float) -> float:
    """Piecewise-linear interpolation; refuse unsupported extrapolation."""
    if not rows or temperature_c < rows[0][0] or temperature_c > rows[-1][0]:
        raise ValueError("The selected temperature is outside the Cast database table.")
    for (t0, v0), (t1, v1) in zip(rows, rows[1:]):
        if t0 <= temperature_c <= t1:
            if t1 == t0:
                return v0
            f = (temperature_c - t0) / (t1 - t0)
            return v0 + f * (v1 - v0)
    return rows[-1][1]
