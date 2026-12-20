"""Headless STEP geometry inspection through an installed FreeCAD kernel."""
import glob
import json
import os
import subprocess


def find_freecad_python():
    """Find a compatible FreeCAD Python runtime on Windows."""
    candidates = []
    configured = os.environ.get("FREECAD_PYTHON")
    if configured:
        candidates.append(configured)

    roots = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramW6432", r"C:\Program Files"),
    ]
    for root in roots:
        if root and os.path.isdir(root):
            candidates.extend(glob.glob(os.path.join(root, "FreeCAD*", "bin", "python.exe")))
    for path in candidates:
        if os.path.isfile(path):
            return os.path.abspath(path)
    return None


_INSPECT_SCRIPT = r'''import json, os, sys
root = os.path.dirname(os.path.dirname(sys.executable))
sys.path.extend([os.path.join(root, "bin"), os.path.join(root, "lib"),
                 os.path.join(root, "Mod", "Import")])
import FreeCAD, Part

def bounds(shape):
    b = shape.BoundBox
    return {"xmin": b.XMin, "xmax": b.XMax, "ymin": b.YMin, "ymax": b.YMax,
            "zmin": b.ZMin, "zmax": b.ZMax, "x": b.XLength, "y": b.YLength,
            "z": b.ZLength}

path = sys.argv[1]
shape = Part.Shape()
shape.read(path)
if shape.isNull():
    raise ValueError("The STEP file did not contain a readable shape.")

solids = list(shape.Solids)
components = []
for index, solid in enumerate(solids, 1):
    b = bounds(solid)
    components.append({"id": index, "name": "Solid %d" % index,
                       "volume_mm3": solid.Volume, "area_mm2": solid.Area,
                       "bounds": b})

# Surface cylinders aligned to the model's Z axis are presented as candidates,
# never silently treated as vents. Faces from one cylinder are merged by axis.
cylinder_axes = {}
for solid_index, solid in enumerate(solids, 1):
    for face in solid.Faces:
        surface = face.Surface
        if not all(hasattr(surface, a) for a in ("Radius", "Axis", "Center")):
            continue
        try:
            radius = float(surface.Radius)
            axis = surface.Axis
            center = surface.Center
            if radius <= 0 or abs(float(axis.z)) < 0.995:
                continue
            fb = face.BoundBox
            if fb.ZLength < 0.5:
                continue
            key = (solid_index, round(radius, 3), round(float(center.x), 2),
                   round(float(center.y), 2))
            entry = cylinder_axes.setdefault(key, {"solid": solid_index,
                "radius": radius, "x": float(center.x), "y": float(center.y),
                "zmin": float(fb.ZMin), "zmax": float(fb.ZMax)})
            entry["zmin"] = min(entry["zmin"], float(fb.ZMin))
            entry["zmax"] = max(entry["zmax"], float(fb.ZMax))
        except Exception:
            pass

grouped = {}
for item in cylinder_axes.values():
    diameter = item["radius"] * 2.0
    height = item["zmax"] - item["zmin"]
    key = (round(diameter, 2), round(height, 1))
    group = grouped.setdefault(key, {"diameter_mm": diameter,
        "height_mm": height, "count": 0, "centers": []})
    group["count"] += 1
    group["centers"].append({"solid": item["solid"], "x": item["x"],
        "y": item["y"], "zmin": item["zmin"], "zmax": item["zmax"]})

result = {"freecad_version": ".".join(FreeCAD.Version()[:3]),
          "overall": bounds(shape), "solid_count": len(solids),
          "volume_mm3": shape.Volume, "area_mm2": shape.Area,
          "components": components,
          "vertical_cylinders": list(grouped.values())}
print(json.dumps(result))
'''


def inspect_step(step_path, timeout=180):
    """Return model bounds, solid measurements, and vertical-cylinder candidates."""
    if os.name != "nt":
        raise RuntimeError("STEP import currently requires FreeCAD on Windows.")
    freecad_python = find_freecad_python()
    if not freecad_python:
        raise RuntimeError(
            "STEP import needs FreeCAD installed. Install FreeCAD 1.0 or newer, "
            "then reopen the vent tracker."
        )

    bin_dir = os.path.dirname(freecad_python)
    env = os.environ.copy()
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = os.pathsep.join((
        os.path.join(os.path.dirname(bin_dir), "lib"),
        os.path.join(os.path.dirname(bin_dir), "Mod", "Import"),
        env.get("PYTHONPATH", ""),
    ))
    result = subprocess.run(
        [freecad_python, "-c", _INSPECT_SCRIPT, os.path.abspath(step_path)],
        cwd=bin_dir, env=env, capture_output=True, text=True,
        timeout=timeout, check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError("FreeCAD could not read this STEP file." +
                           ("\n" + detail[-1800:] if detail else ""))
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError("FreeCAD returned unreadable geometry data.") from exc
