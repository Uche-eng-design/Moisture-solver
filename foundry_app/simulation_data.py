"""Safe data contract and field discovery for saved 3D simulations.

The first supported portable format is NumPy NPZ with ``allow_pickle=False``.
Raw solver fields are retained separately from derived gas-volume fields so a
viewer cannot mistake steam-only output for total binder-plus-steam gas.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import json
import math

import numpy as np


@dataclass(frozen=True)
class CompatibilityCheck:
    name: str
    status: str  # passed, warning, unavailable, failed
    detail: str


@dataclass(frozen=True)
class SimulationDataset:
    path: str
    times_s: np.ndarray
    lengths_xyz_m: tuple[float, float, float] | None
    sand_mask: np.ndarray
    fields: dict[str, np.ndarray]
    checks: tuple[CompatibilityCheck, ...]
    metadata: dict

    @property
    def grid_shape(self) -> tuple[int, int, int]:
        return self.sand_mask.shape

    @property
    def available_fields(self) -> tuple[str, ...]:
        return tuple(self.fields)


FIELD_KEYS = (
    ("temperature_c", "Temperature", "°C"),
    ("liquid_water_kg_m3", "Liquid water", "kg/m³"),
    ("vapour_water_kg_m3", "Steam inventory density", "kg/m³"),
    ("vapour_partial_pressure_pa", "Steam partial pressure", "Pa"),
    ("richards_volumetric_water_content", "Richards liquid-water content", "m³/m³"),
    ("gas_pressure_pa", "Total gas pressure", "Pa"),
    ("binder_gas_mass_kg_per_cell", "Binder gas inventory", "kg/cell"),
    ("permeability_m2", "Permeability", "m²"),
)


def _time_field(array: np.ndarray, times: np.ndarray, shape: tuple[int, int, int],
                name: str, mask: np.ndarray | None = None) -> np.ndarray:
    values = np.asarray(array, dtype=float)
    if values.shape == shape:
        values = np.broadcast_to(values, (len(times),) + shape)
    if values.shape != (len(times),) + shape:
        raise ValueError(f"Field {name!r} must have shape {shape} or {(len(times),) + shape}; got {values.shape}.")
    checked = values if mask is None else values[:, mask]
    if not np.all(np.isfinite(checked)):
        raise ValueError(f"Field {name!r} contains NaN or infinite values in active sand cells.")
    return values.copy()


def load_npz_simulation(
    path: str | Path,
    progress: Callable[[str, str], None] | None = None,
) -> SimulationDataset:
    """Load an NPZ archive and report field-by-field availability/validity.

    The archive must contain ``times_s`` and at least one 3D field. Optional
    metadata keys are ``lengths_xyz_m`` and scalar JSON ``metadata_json``.
    Unknown keys are ignored; object arrays are rejected by NumPy.
    """
    source_path = Path(path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Simulation file does not exist: {source_path}")
    checks: list[CompatibilityCheck] = []

    def report(name: str, status: str, detail: str) -> None:
        check = CompatibilityCheck(name, status, detail)
        checks.append(check)
        if progress is not None:
            progress(name, status)

    report("Simulation metadata", "checking", "Reading saved times, grid shape and units.")
    with np.load(str(source_path), allow_pickle=False) as archive:
        keys = set(archive.files)
        if "times_s" not in keys:
            raise ValueError("This archive has no times_s field; it is not a supported transient simulation archive.")
        times = np.asarray(archive["times_s"], dtype=float)
        if times.ndim != 1 or times.size < 1 or np.any(~np.isfinite(times)) or (times.size > 1 and np.any(np.diff(times) <= 0)):
            raise ValueError("times_s must be a finite, strictly increasing one-dimensional array.")
        metadata = {}
        if "metadata_json" in keys:
            raw_metadata = archive["metadata_json"]
            if raw_metadata.ndim != 0:
                raise ValueError("metadata_json must be a scalar UTF-8 JSON string.")
            try:
                metadata = json.loads(str(raw_metadata.item()))
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError(f"metadata_json is invalid: {exc}")
            if not isinstance(metadata, dict):
                raise ValueError("metadata_json must contain a JSON object.")
        raw_mask = archive["sand_mask"] if "sand_mask" in keys else None
        if raw_mask is None:
            candidates = [np.asarray(archive[key]) for key, _, _ in FIELD_KEYS if key in keys]
            if not candidates:
                raise ValueError("No supported 3D physical fields were found in this archive.")
            candidate = candidates[0]
            shape = tuple(candidate.shape[-3:]) if candidate.ndim >= 3 else ()
            if len(shape) != 3:
                raise ValueError("No 3D field shape could be inferred from this archive.")
            mask = np.ones(shape, dtype=bool)
            report("Spatial mask", "warning", "No sand_mask found; treating every grid cell as sand.")
        else:
            mask = np.asarray(raw_mask, dtype=bool)
            if mask.ndim != 3 or not np.any(mask):
                raise ValueError("sand_mask must be a non-empty 3D array ordered z,y,x.")
            shape = tuple(mask.shape)
            report("Spatial mask", "passed", f"Loaded sand/cavity mask for grid {shape[2]} × {shape[1]} × {shape[0]} (x × y × z).")

        lengths = None
        if "lengths_xyz_m" in keys:
            raw_lengths = tuple(float(value) for value in np.asarray(archive["lengths_xyz_m"], dtype=float).ravel())
            if len(raw_lengths) != 3 or any(not math.isfinite(value) or value <= 0 for value in raw_lengths):
                raise ValueError("lengths_xyz_m must contain three positive finite values in X,Y,Z order.")
            lengths = raw_lengths
            report("Grid coordinates", "passed", f"Cartesian domain lengths: {lengths[0]:g}, {lengths[1]:g}, {lengths[2]:g} m.")
        else:
            report("Grid coordinates", "warning", "Physical domain lengths are missing; slice axes will use cell indices.")
        report("Time steps", "passed", f"{len(times)} strictly increasing saved time sample(s).")

        fields: dict[str, np.ndarray] = {}
        for key, label, units in FIELD_KEYS:
            if key not in keys:
                report(label, "unavailable", f"{key} is not saved in this file.")
                continue
            try:
                values = _time_field(archive[key], times, shape, key, mask)
                if np.any(values[:, mask] < 0) and key not in ("temperature_c",):
                    raise ValueError(f"Field {key!r} contains negative physical values.")
            except ValueError as exc:
                report(label, "failed", str(exc))
                continue
            fields[key] = values
            report(label, "passed", f"Shape {values.shape}; units {units}.")

        if "vapour_water_kg_m3" in fields and lengths is not None:
            nx, ny, nz = shape[2], shape[1], shape[0]
            cell_volume = lengths[0] * lengths[1] * lengths[2] / (nx * ny * nz)
            fields["steam_reference_volume_cm3_per_cell"] = (
                fields["vapour_water_kg_m3"] * cell_volume / 0.01801528
                * 8.31446261815324 * 273.15 / 101325.0 * 1e6
            )
            report("Steam reference volume", "passed", "Derived from water-vapour mass at 0 °C and 101.325 kPa; excludes condensed water and binder gas.")
        else:
            report("Steam reference volume", "unavailable", "Requires a steam field and physical cell dimensions.")

        if "gas_pressure_pa" in fields:
            fields["gas_pressure_kpa"] = fields["gas_pressure_pa"] / 1000.0
        if "vapour_partial_pressure_pa" in fields:
            fields["steam_partial_pressure_kpa"] = fields["vapour_partial_pressure_pa"] / 1000.0
        if "gas_species_mass_kg" in keys:
            report("Gas species inventory", "warning", "Species inventory is present but requires species names and molar masses before a total gas volume can be derived.")
        else:
            report("Gas species inventory", "unavailable", "No multi-species gas inventory is stored; steam-only maps must not be described as total gas.")

    return SimulationDataset(str(source_path), times.copy(), lengths, mask.copy(),
                             fields, tuple(checks), metadata)


def dataset_from_moisture_result(result) -> SimulationDataset:
    """Expose available 3D heat/steam outputs through the same field contract."""
    archive_fields = {
        "times_s": result.times_s,
        "temperature_c": result.temperature_c,
        "liquid_water_kg_m3": result.liquid_water_kg_m3,
        "vapour_water_kg_m3": result.vapour_water_kg_m3,
        "vapour_partial_pressure_pa": result.vapour_partial_pressure_pa,
        "sand_mask": result.sand_mask,
        "lengths_xyz_m": np.asarray(result.lengths_m, dtype=float),
    }
    fields = {key: _time_field(value, np.asarray(result.times_s), tuple(result.grid_shape),
                               key, np.asarray(result.sand_mask, dtype=bool))
              for key, value in archive_fields.items()
              if key in dict((name, label) for name, label, _ in FIELD_KEYS)}
    nx, ny, nz = result.grid_shape[2], result.grid_shape[1], result.grid_shape[0]
    cell_volume = result.lengths_m[0] * result.lengths_m[1] * result.lengths_m[2] / (nx * ny * nz)
    fields["steam_reference_volume_cm3_per_cell"] = (
        result.vapour_water_kg_m3 * cell_volume / 0.01801528
        * 8.31446261815324 * 273.15 / 101325.0 * 1e6
    )
    fields["steam_partial_pressure_kpa"] = result.vapour_partial_pressure_pa / 1000.0
    checks = [
        CompatibilityCheck("Temperature", "passed", "Available as a 3D field (°C)."),
        CompatibilityCheck("Liquid water", "passed", "Available as a 3D field (kg/m³)."),
        CompatibilityCheck("Steam inventory", "passed", "Available as water-vapour mass density; liquid is excluded."),
        CompatibilityCheck("Steam reference volume", "passed", "Derived at 0 °C and 101.325 kPa; excludes binder gas."),
        CompatibilityCheck("Steam partial pressure", "passed", "Available; this is not total gas pressure."),
        CompatibilityCheck("Binder gas inventory", "unavailable", "Not computed by the current heat/steam solver."),
        CompatibilityCheck("Total gas pressure", "unavailable", "Not computed by the current heat/steam solver."),
        CompatibilityCheck("Permeability", "warning", "The solver uses configured permeability; no spatial permeability field is saved."),
        CompatibilityCheck("Richards liquid-water content", "unavailable", "No separate mobile-liquid solve was requested for this run."),
    ]
    if getattr(result, "richards_coupled", False):
        fields["richards_volumetric_water_content"] = result.liquid_water_kg_m3 / 1000.0
        checks[-1] = CompatibilityCheck(
            "Richards liquid-water content", "passed",
            "Coupled liquid content after transport and phase change, in m³/m³.",
        )
    return SimulationDataset("in-memory 3D heat/steam result", np.asarray(result.times_s).copy(),
                             tuple(result.lengths_m), np.asarray(result.sand_mask).copy(),
                             fields, tuple(checks), {"solver": "moisture_solver_3d"})


def save_moisture_result_npz(result, path: str | Path,
                             extra_fields: dict[str, np.ndarray] | None = None) -> None:
    """Write a portable field archive without object arrays or pickle data."""
    metadata = {
        "solver": "Foundry Workbench 3D heat/steam research model",
        "schema_version": 1,
        "grid_order": "time,z,y,x",
        "temperature_units": "degC",
        "liquid_water_units": "kg/m3 bulk mould",
        "vapour_water_units": "kg/m3 bulk mould",
        "steam_pressure_units": "Pa partial pressure",
        "gas_species_scope": "water vapour only; no dry air or binder gas inventory",
        "physical_validation": "experimental; not independently validated",
    }
    payload = dict(
        times_s=result.times_s, temperature_c=result.temperature_c,
        liquid_water_kg_m3=result.liquid_water_kg_m3,
        vapour_water_kg_m3=result.vapour_water_kg_m3,
        vapour_partial_pressure_pa=result.vapour_partial_pressure_pa,
        evaporation_kg_m3_s=result.evaporation_kg_m3_s,
        condensation_kg_m3_s=result.condensation_kg_m3_s,
        sand_mask=result.sand_mask, lengths_xyz_m=np.asarray(result.lengths_m),
        metadata_json=np.asarray(json.dumps(metadata, sort_keys=True)),
    )
    if getattr(result, "richards_coupled", False):
        payload["richards_volumetric_water_content"] = result.liquid_water_kg_m3 / 1000.0
        metadata["richards_coupled"] = True
        payload["metadata_json"] = np.asarray(json.dumps(metadata, sort_keys=True))
    if extra_fields:
        for name, values in extra_fields.items():
            if name in payload or name not in dict((key, label) for key, label, _ in FIELD_KEYS):
                raise ValueError(f"Unsupported or reserved simulation field name: {name!r}.")
            payload[name] = np.asarray(values)
    np.savez_compressed(str(path), **payload)
