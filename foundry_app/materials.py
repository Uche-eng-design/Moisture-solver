"""Transparent thermal-property calculations with explicit input provenance."""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class AlloyHeatCapacity:
    """Source-tracked alloy Cp entry; equations return J/g/K with T in K."""

    key: str
    label: str
    composition: str
    coefficients_j_gk: tuple[float, float, float] | None
    min_temperature_k: float
    max_temperature_k: float
    anchor_points_c_j_kgk: tuple[tuple[float, float], ...]
    source: str
    source_url: str
    source_note: str

    def cp_j_kgk(self, temperature_c: float) -> float:
        if self.coefficients_j_gk is None:
            for anchor_c, cp in self.anchor_points_c_j_kgk:
                if abs(temperature_c - anchor_c) <= 0.05:
                    return cp
            anchors = ", ".join(f"{t:g} °C" for t, _ in self.anchor_points_c_j_kgk)
            raise PropertyError(f"{self.label} has source values only at {anchors}; no interpolation is applied.")
        temperature_k = temperature_c + 273.15
        if not self.min_temperature_k <= temperature_k <= self.max_temperature_k:
            raise PropertyError(
                f"{self.label} source equation is valid from "
                f"{self.min_temperature_k - 273.15:.1f} to "
                f"{self.max_temperature_k - 273.15:.1f} °C; "
                f"requested {temperature_c:.1f} °C."
            )
        a, b, c = self.coefficients_j_gk
        cp = (a + b * temperature_k + c * temperature_k * temperature_k) * 1000.0
        if not math.isfinite(cp) or cp <= 0:
            raise PropertyError(f"{self.label} equation returned a non-positive specific heat.")
        return cp

    def cp_range_j_kgk(self) -> tuple[float, float]:
        """Return the equation-output span or listed anchor-value span, not uncertainty."""
        if self.coefficients_j_gk is None:
            values = [cp for _, cp in self.anchor_points_c_j_kgk]
            return min(values), max(values)
        temps = [self.min_temperature_k, self.max_temperature_k]
        _, b, c = self.coefficients_j_gk
        if c != 0:
            vertex = -b / (2.0 * c)
            if self.min_temperature_k <= vertex <= self.max_temperature_k:
                temps.append(vertex)
        values = [self._cp_j_kgk_at_k(t) for t in temps]
        return min(values), max(values)

    def _cp_j_kgk_at_k(self, temperature_k: float) -> float:
        a, b, c = self.coefficients_j_gk
        return (a + b * temperature_k + c * temperature_k * temperature_k) * 1000.0


ALLOY_CP_LIBRARY = {
    "A319": AlloyHeatCapacity(
        key="A319", label="A319 (LM4; nominal Al-5Si-3Cu)",
        composition="Al-3Cu-5Si-1Zn-0.35Ni-0.4Mn-0.1Mg (wt%)",
        coefficients_j_gk=(0.7473, 2e-4, 5e-7),
        min_temperature_k=298.0, max_temperature_k=780.0,
        anchor_points_c_j_kgk=(),
        source="Valencia & Quested (2008), ASM Handbook Vol. 15, Table 4, ref. 16",
        source_url="https://doi.org/10.1361/asmhba0005240",
        source_note="Compiled handbook entry; do not extrapolate or treat as a universal A319 specification.",
    ),
    "A356": AlloyHeatCapacity(
        key="A356", label="A356 (LM25; nominal Al-7Si-0.5Mg)",
        composition="Al-7Si-0.5Fe-0.4Mg-0.3Mn-0.2Cu-0.1Ni-0.2Ti (wt%)",
        # The compiled chapter's polynomial does not reproduce its own listed
        # Cp-at-25-C value when evaluated at 298 K; retain only its stated
        # anchors until the primary Ref. 16 data are independently checked.
        coefficients_j_gk=None,
        min_temperature_k=298.0, max_temperature_k=840.0,
        anchor_points_c_j_kgk=((25.0, 880.0), (613.85, 1160.0)),
        source="Valencia & Quested (2008), ASM Handbook Vol. 15, Table 4, ref. 16",
        source_url="https://doi.org/10.1361/asmhba0005240",
        source_note="The chapter's printed polynomial conflicts with its own Cp-at-25-°C entry on direct evaluation; only the table's 25-°C and liquidus Cp anchors are exposed, with no interpolation. Verify against Ref. 16 before broader use.",
    ),
}


class PropertyError(ValueError):
    pass


@dataclass(frozen=True)
class ThermalProperties:
    density_kg_m3: float
    specific_heat_j_kgk: float
    conductivity_w_mk: float | None = None
    diffusivity_m2_s: float | None = None
    source: str = "user-measured"
    temperature_c: float | None = None
    material_label: str = ""

    def validate(self) -> None:
        if not math.isfinite(self.density_kg_m3) or not math.isfinite(self.specific_heat_j_kgk) or self.density_kg_m3 <= 0 or self.specific_heat_j_kgk <= 0:
            raise PropertyError("Density and specific heat must be positive.")
        if self.conductivity_w_mk is not None and (not math.isfinite(self.conductivity_w_mk) or self.conductivity_w_mk <= 0):
            raise PropertyError("Thermal conductivity must be positive.")
        if self.diffusivity_m2_s is not None and (not math.isfinite(self.diffusivity_m2_s) or self.diffusivity_m2_s <= 0):
            raise PropertyError("Thermal diffusivity must be positive.")
        if self.conductivity_w_mk is None and self.diffusivity_m2_s is None:
            raise PropertyError("Provide conductivity or diffusivity to derive the other value.")
        if self.conductivity_w_mk is not None and self.diffusivity_m2_s is not None:
            derived = self.conductivity_w_mk / (self.density_kg_m3 * self.specific_heat_j_kgk)
            if abs(derived - self.diffusivity_m2_s) > max(derived, self.diffusivity_m2_s) * 0.02:
                raise PropertyError("Entered conductivity and diffusivity disagree by more than 2%; review units or measurements.")

    @property
    def volumetric_heat_capacity_j_m3k(self) -> float:
        self.validate()
        return self.density_kg_m3 * self.specific_heat_j_kgk

    def complete(self) -> "ThermalProperties":
        self.validate()
        rho_cp = self.density_kg_m3 * self.specific_heat_j_kgk
        if self.conductivity_w_mk is None:
            conductivity = self.diffusivity_m2_s * rho_cp
            return ThermalProperties(**{**self.__dict__, "conductivity_w_mk": conductivity})
        if self.diffusivity_m2_s is None:
            diffusivity = self.conductivity_w_mk / rho_cp
            return ThermalProperties(**{**self.__dict__, "diffusivity_m2_s": diffusivity})
        return self


def derive_property_ranges(
    *, density_kg_m3: tuple[float, float],
    specific_heat_j_kgk: tuple[float, float],
    conductivity_w_mk: tuple[float, float],
) -> tuple[float, float]:
    """Conservative alpha interval from independent min/max measurements."""
    rho_min, rho_max = density_kg_m3
    cp_min, cp_max = specific_heat_j_kgk
    k_min, k_max = conductivity_w_mk
    endpoints = (rho_min, rho_max, cp_min, cp_max, k_min, k_max)
    if any(not math.isfinite(value) or value <= 0 for value in endpoints):
        raise PropertyError("Range endpoints must be positive and finite.")
    if rho_min > rho_max or cp_min > cp_max or k_min > k_max:
        raise PropertyError("Each range must be ordered from minimum to maximum.")
    return k_min / (rho_max * cp_max), k_max / (rho_min * cp_min)


def reference_note(method: str) -> str:
    """Return a warning/provenance string; no literature mean is auto-applied."""
    return (
        f"Method recorded as {method!r}. Published green-sand property values are "+
        "recipe-, compaction-, temperature-, and measurement-method-dependent. "+
        "Enter measured values or identify a source and validity range; no universal default is inferred."
    )
