"""Geometry checks and generated cavity specifications.

All dimensions are SI metres at this boundary. The current generator represents
simple box, cylinder, or sphere cavities. CAD export is delegated to a licensed
or otherwise installed geometry kernel; this module does not approximate an
arbitrary imported STEP model as a watertight solid.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from pathlib import Path
import math


class GeometryError(ValueError):
    """Raised when mould/cavity dimensions cannot describe an enclosed mould."""


@dataclass(frozen=True)
class Dimensions3D:
    x_m: float
    y_m: float
    z_m: float

    def validate(self, label: str) -> None:
        values = (self.x_m, self.y_m, self.z_m)
        if any(not math.isfinite(value) or value <= 0 for value in values):
            raise GeometryError(f"{label} dimensions must all be greater than zero.")


@dataclass(frozen=True)
class EnclosureCheck:
    valid: bool
    side_clearance_x_m: float
    side_clearance_y_m: float
    bottom_clearance_m: float
    top_clearance_m: float
    messages: tuple[str, ...]


def check_cavity_enclosure(
    mould: Dimensions3D,
    cavity: Dimensions3D,
    *,
    cavity_offset_x_m: float | None = None,
    cavity_offset_y_m: float | None = None,
    cavity_bottom_m: float = 0.0,
) -> EnclosureCheck:
    """Check a cavity's axis-aligned bounding box against the mould stock.

    Offsets are measured from the mould's lower X/Y/Z faces. If X/Y offsets are
    omitted the cavity is centred. A zero bottom clearance is permitted as a
    geometric boundary, but may be rejected by the user's manufacturing rule.
    """
    mould.validate("Mould")
    cavity.validate("Cavity")
    if cavity.x_m >= mould.x_m or cavity.y_m >= mould.y_m or cavity.z_m >= mould.z_m:
        raise GeometryError("Every mould dimension must be strictly greater than its corresponding cavity dimension.")
    if not math.isfinite(cavity_bottom_m) or cavity_bottom_m < 0 or cavity_bottom_m + cavity.z_m > mould.z_m:
        raise GeometryError("Cavity vertical position places it outside the mould.")

    ox = (mould.x_m - cavity.x_m) / 2 if cavity_offset_x_m is None else cavity_offset_x_m
    oy = (mould.y_m - cavity.y_m) / 2 if cavity_offset_y_m is None else cavity_offset_y_m
    if not math.isfinite(ox) or not math.isfinite(oy):
        raise GeometryError("Cavity offsets must be finite numbers.")
    if ox < 0 or ox + cavity.x_m > mould.x_m or oy < 0 or oy + cavity.y_m > mould.y_m:
        raise GeometryError("Cavity X/Y offset places it outside the mould.")

    cx = min(ox, mould.x_m - (ox + cavity.x_m))
    cy = min(oy, mould.y_m - (oy + cavity.y_m))
    cz_top = mould.z_m - cavity_bottom_m - cavity.z_m
    return EnclosureCheck(
        valid=True,
        side_clearance_x_m=cx,
        side_clearance_y_m=cy,
        bottom_clearance_m=cavity_bottom_m,
        top_clearance_m=cz_top,
        messages=("Cavity is enclosed by the mould stock.",),
    )


@dataclass(frozen=True)
class CavitySpec:
    shape: Literal["box", "cylinder", "sphere"]
    dimensions: Dimensions3D
    axis: Literal["x", "y", "z"] = "z"

    def volume_m3(self) -> float:
        import math

        self.dimensions.validate("Cavity")
        if self.shape == "box":
            return self.dimensions.x_m * self.dimensions.y_m * self.dimensions.z_m
        if self.shape == "cylinder":
            if self.axis not in {"x", "y", "z"}:
                raise GeometryError("A cylindrical cavity axis must be x, y, or z.")
            axis_length = getattr(self.dimensions, f"{self.axis}_m")
            radial = [getattr(self.dimensions, f"{axis}_m") for axis in "xyz" if axis != self.axis]
            if abs(radial[0] - radial[1]) > max(radial) * 1e-6:
                raise GeometryError("A cylinder requires equal diameters on its two radial axes.")
            radius = radial[0] / 2
            return math.pi * radius * radius * axis_length
        if self.shape == "sphere":
            if max(self.dimensions.x_m, self.dimensions.y_m, self.dimensions.z_m) - min(
                self.dimensions.x_m, self.dimensions.y_m, self.dimensions.z_m
            ) > max(self.dimensions.x_m, self.dimensions.y_m, self.dimensions.z_m) * 1e-6:
                raise GeometryError("A sphere requires equal dimensions on all axes.")
            return math.pi * self.dimensions.x_m**3 / 6
        raise GeometryError(f"Unsupported cavity shape: {self.shape}")


@dataclass(frozen=True)
class CylindricalLadleSpec:
    """Simplified cylindrical ladle with a uniform refractory lining."""

    outer_diameter_m: float
    overall_height_m: float
    side_lining_thickness_m: float
    bottom_lining_thickness_m: float

    def validate(self) -> None:
        values = (self.outer_diameter_m, self.overall_height_m,
                  self.side_lining_thickness_m, self.bottom_lining_thickness_m)
        if any(not math.isfinite(value) or value <= 0 for value in values):
            raise GeometryError("Ladle dimensions and lining thicknesses must be finite and greater than zero.")
        if 2 * self.side_lining_thickness_m >= self.outer_diameter_m:
            raise GeometryError("Side lining leaves no internal ladle diameter.")
        if self.bottom_lining_thickness_m >= self.overall_height_m:
            raise GeometryError("Bottom lining must be thinner than the overall ladle height.")

    @property
    def inner_diameter_m(self) -> float:
        self.validate()
        return self.outer_diameter_m - 2 * self.side_lining_thickness_m

    @property
    def usable_depth_m(self) -> float:
        self.validate()
        return self.overall_height_m - self.bottom_lining_thickness_m

    @property
    def nominal_capacity_m3(self) -> float:
        return math.pi * (self.inner_diameter_m / 2) ** 2 * self.usable_depth_m


def write_openscad_ladle(destination: str | Path, ladle: CylindricalLadleSpec) -> Path:
    """Write a simple open-top, cylindrical lined ladle model in millimetres."""
    ladle.validate()
    outer_d, height, side, bottom = (
        ladle.outer_diameter_m * 1000,
        ladle.overall_height_m * 1000,
        ladle.side_lining_thickness_m * 1000,
        ladle.bottom_lining_thickness_m * 1000,
    )
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "// Simplified open-top cylindrical ladle and refractory cavity; units mm\n"
        f"outer_diameter = {outer_d:.9g};\n"
        f"overall_height = {height:.9g};\n"
        f"side_lining = {side:.9g};\n"
        f"bottom_lining = {bottom:.9g};\n"
        "difference() {\n"
        "  cylinder(h=overall_height, d=outer_diameter, $fn=96);\n"
        "  translate([0, 0, bottom_lining])\n"
        "    cylinder(h=overall_height-bottom_lining+1, d=outer_diameter-2*side_lining, $fn=96);\n"
        "}\n",
        encoding="utf-8",
    )
    return target


def write_openscad_mould(
    destination: str | Path,
    mould: Dimensions3D,
    cavity: Dimensions3D,
    *,
    cavity_bottom_m: float,
    cavity_offset_x_m: float | None = None,
    cavity_offset_y_m: float | None = None,
    cavity_shape: Literal["box", "cylinder", "sphere"] = "box",
    cavity_axis: Literal["x", "y", "z"] = "z",
) -> Path:
    """Write an editable OpenSCAD mould block with box, cylinder or sphere cavity (mm)."""
    check_cavity_enclosure(
        mould, cavity, cavity_offset_x_m=cavity_offset_x_m,
        cavity_offset_y_m=cavity_offset_y_m, cavity_bottom_m=cavity_bottom_m,
    )
    ox = (mould.x_m - cavity.x_m) / 2 if cavity_offset_x_m is None else cavity_offset_x_m
    oy = (mould.y_m - cavity.y_m) / 2 if cavity_offset_y_m is None else cavity_offset_y_m
    cavity_volume = CavitySpec(cavity_shape, cavity, cavity_axis).volume_m3()
    vals = [mould.x_m, mould.y_m, mould.z_m, cavity.x_m, cavity.y_m, cavity.z_m, ox, oy, cavity_bottom_m]
    vals_mm = [value * 1000 for value in vals]
    if cavity_shape == "box":
        cutout = "  translate(offset) cube(cavity, center=false);\n"
    elif cavity_shape == "cylinder":
        axis_index = "xyz".index(cavity_axis)
        radial = [vals_mm[3 + index] for index, axis in enumerate("xyz") if axis != cavity_axis]
        diameter = radial[0]
        axis_length = vals_mm[3 + axis_index]
        center = [vals_mm[6] + vals_mm[3] / 2,
                  vals_mm[7] + vals_mm[4] / 2,
                  vals_mm[8] + vals_mm[5] / 2]
        rotation = {"x": "[0, 90, 0]", "y": "[90, 0, 0]", "z": "[0, 0, 0]"}[cavity_axis]
        cutout = (f"  translate([{center[0]:.9g}, {center[1]:.9g}, {center[2]:.9g}])\n"
                  f"    rotate({rotation}) cylinder(h={axis_length:.9g}, d={diameter:.9g}, center=true, $fn=96);\n")
    else:
        center = [vals_mm[6] + vals_mm[3] / 2,
                  vals_mm[7] + vals_mm[4] / 2,
                  vals_mm[8] + vals_mm[5] / 2]
        cutout = (f"  translate([{center[0]:.9g}, {center[1]:.9g}, {center[2]:.9g}])\n"
                  f"    sphere(d={vals_mm[3]:.9g}, $fn=96);\n")
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"// Generated parametric mould block with {cavity_shape} cavity; units mm\n"
        f"mould = [{vals_mm[0]:.9g}, {vals_mm[1]:.9g}, {vals_mm[2]:.9g}];\n"
        f"cavity = [{vals_mm[3]:.9g}, {vals_mm[4]:.9g}, {vals_mm[5]:.9g}];\n"
        f"offset = [{vals_mm[6]:.9g}, {vals_mm[7]:.9g}, {vals_mm[8]:.9g}];\n"
        f"cavity_geometric_volume_m3 = {cavity_volume:.12g};\n"
        "difference() {\n"
        "  cube(mould, center=false);\n"
        + cutout +
        "}\n",
        encoding="utf-8",
    )
    return target
