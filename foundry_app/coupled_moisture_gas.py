"""Partitioned cavity-pressure/3D-steam co-simulation.

This driver iterates the existing 3D heat/steam model against the transient
ideal-gas cavity network. Steam crossing the mould/cavity interface becomes a
source to the cavity inventory; the resulting cavity water-vapour partial
pressure is fed back to the mould boundary until the exchange is consistent.

The sand gas network is a reduced-order aggregate node. It does not yet
resolve dry-air/binder species at every voxel or close liquid/heat advection.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np

from .coupled_gas_network import (
    GasNetworkConfig, GasNetworkResult, add_binder_sources, simulate_gas_network,
)
from .binder_kinetics import BinderKineticsConfig, BinderReaction, simulate_binder_release
from .moisture_solver_3d import (
    MoistureGrid3DConfig, MoistureGrid3DResult, _psat_if97_array,
    simulate_moisture_grid_3d,
)


WATER_VAPOUR_MOLAR_MASS_KG_MOL = 0.01801528


@dataclass(frozen=True)
class CoupledMoistureGasResult:
    moisture: MoistureGrid3DResult
    gas: GasNetworkResult
    cavity_water_vapour_pressure_pa: np.ndarray
    outer_iterations: int
    pressure_residual_pa: float
    sand_node_index: int
    cavity_node_index: int
    combined_water_balance_error_kg: float


def simulate_coupled_moisture_gas(
    times_s: Sequence[float],
    hot_face_temperatures_c,
    moisture_config: MoistureGrid3DConfig,
    gas_config: GasNetworkConfig,
    cavity_gas_temperature_k: Sequence[float],
    *,
    sand_node_index: int,
    cavity_node_index: int,
    water_vapour_species_index: int,
    other_species_source_mol_s: np.ndarray | None = None,
    cavity_gas_volume_history_m3: Sequence[float] | None = None,
    binder_reaction: BinderReaction | None = None,
    binder_total_mass_kg: float = 0.0,
    binder_gas_species_index: int | None = None,
    max_outer_iterations: int = 12,
    pressure_tolerance_pa: float = 5.0,
    relaxation: float = 0.6,
    richards_config=None,
) -> CoupledMoistureGasResult:
    """Iterate cavity vapour pressure between mould and reduced gas network.

    The supplied two-node network must contain an aggregate sand node, a
    cavity node, and cavity vent paths. The sand-node gas temperature is the
    volume average of the current thermal solve; cavity temperature is
    supplied as a measured/assumed history.
    `other_species_source_mol_s` supplies measured/fitted source histories for
    non-water gases and has shape `(time-1,node,species)`; omitted sources are
    zero. Outer sand faces are made gas-tight so water vapour is transferred
    through the modeled cavity interface and leaves through network vents.
    """
    moisture_config.validate()
    gas_config.validate()
    times = np.asarray(times_s, dtype=float)
    if moisture_config.cavity_bounds_m is None:
        raise ValueError("Coupled mould/cavity gas transport requires a defined 3D cavity.")
    node_count, species_count = len(gas_config.node_names), len(gas_config.species)
    if node_count != 2:
        raise ValueError("This first coupled driver requires exactly two gas nodes: aggregate sand and cavity.")
    if not (0 <= sand_node_index < node_count and 0 <= cavity_node_index < node_count
            and sand_node_index != cavity_node_index):
        raise ValueError("Choose two distinct valid gas nodes for aggregate sand and cavity gas.")
    if not 0 <= water_vapour_species_index < species_count:
        raise ValueError("Water-vapour species index is outside the network species table.")
    if not isinstance(max_outer_iterations, int) or max_outer_iterations < 1:
        raise ValueError("Maximum outer iterations must be a positive integer.")
    if not np.isfinite(pressure_tolerance_pa) or pressure_tolerance_pa <= 0:
        raise ValueError("Pressure tolerance must be positive and finite.")
    if not np.isfinite(relaxation) or not 0 < relaxation <= 1:
        raise ValueError("Outer pressure relaxation must be in (0,1].")
    cavity_temperature = np.asarray(cavity_gas_temperature_k, dtype=float)
    if cavity_temperature.shape != times.shape or np.any(~np.isfinite(cavity_temperature)) or np.any(cavity_temperature <= 0):
        raise ValueError(f"Cavity-gas temperature history must have positive finite shape ({len(times)},) K.")
    if other_species_source_mol_s is None:
        other_sources = np.zeros((len(times) - 1, node_count, species_count), dtype=float)
    else:
        other_sources = np.asarray(other_species_source_mol_s, dtype=float).copy()
        if other_sources.shape != (len(times) - 1, node_count, species_count) or np.any(~np.isfinite(other_sources)):
            raise ValueError(f"Other-species sources must have finite shape ({len(times)-1}, {node_count}, {species_count}) mol/s.")
    if np.any(other_sources[:, :, water_vapour_species_index] != 0):
        raise ValueError("Do not add a second water-vapour source: cavity steam transfer is assembled from the mould solver.")
    if binder_reaction is None:
        if binder_total_mass_kg != 0 or binder_gas_species_index is not None:
            raise ValueError("Binder mass and species index require a fitted binder reaction.")
    else:
        binder_reaction.validate()
        if not np.isfinite(binder_total_mass_kg) or binder_total_mass_kg <= 0:
            raise ValueError("A binder release calculation needs positive finite total binder mass in the modeled sand domain.")
        if (binder_gas_species_index is None or not 0 <= binder_gas_species_index < species_count
                or binder_gas_species_index == water_vapour_species_index):
            raise ValueError("Choose a valid non-water gas species index for binder products.")

    initial_cavity_vapour = (gas_config.initial_mole_fractions_by_node[cavity_node_index][water_vapour_species_index]
                             * gas_config.initial_pressure_pa_by_node[cavity_node_index])
    cavity_pressure = np.full(len(times), initial_cavity_vapour, dtype=float)
    volume_history = None
    if cavity_gas_volume_history_m3 is not None:
        volume_history = np.asarray(cavity_gas_volume_history_m3, dtype=float)
        if volume_history.shape != times.shape or np.any(~np.isfinite(volume_history)) or np.any(volume_history <= 0):
            raise ValueError("Cavity gas volume history must contain one positive finite m³ value per time sample.")

    sealed_moisture_config = replace(moisture_config, open_vapour_faces=())
    latest_moisture = latest_gas = None
    residual = float("inf")
    for iteration in range(1, max_outer_iterations + 1):
        latest_moisture = simulate_moisture_grid_3d(
            times, hot_face_temperatures_c, sealed_moisture_config,
            cavity_vapour_pressure_pa=cavity_pressure,
            richards_config=richards_config,
        )
        source = other_sources.copy()
        # Positive interface exchange leaves the sand and enters the cavity.
        source[:, cavity_node_index, water_vapour_species_index] += (
            latest_moisture.cavity_exchange_rate_kg_s[1:]
            / WATER_VAPOUR_MOLAR_MASS_KG_MOL
        )
        sand_mask = latest_moisture.sand_mask
        if binder_reaction is not None:
            sand_cells = int(np.count_nonzero(sand_mask))
            binder_config = BinderKineticsConfig(
                binder_mass_by_cell_kg=tuple(np.full(sand_cells, binder_total_mass_kg / sand_cells)),
                reactions=(binder_reaction,),
            )
            binder_result = simulate_binder_release(
                times, latest_moisture.temperature_c[:, sand_mask], binder_config,
            )
            binder_sources = add_binder_sources(
                binder_result, np.zeros(sand_cells, dtype=np.int64),
                node_count=node_count,
                species_index_by_reaction={binder_reaction.name: binder_gas_species_index},
                species_count=species_count,
            )
            source += binder_sources
        sand_temperature_k = np.mean(latest_moisture.temperature_c[:, sand_mask], axis=1) + 273.15
        temperatures_for_network = np.empty((len(times), node_count), dtype=float)
        temperatures_for_network[:, sand_node_index] = sand_temperature_k
        temperatures_for_network[:, cavity_node_index] = cavity_temperature
        cell_volume = np.prod(np.asarray(latest_moisture.lengths_m)
                              / np.asarray((latest_moisture.grid_shape[2],
                                            latest_moisture.grid_shape[1],
                                            latest_moisture.grid_shape[0])))
        bulk_sand_volume = float(np.count_nonzero(sand_mask) * cell_volume)
        cavity_volume = float(np.count_nonzero(~sand_mask) * cell_volume)
        liquid_volume = np.sum(latest_moisture.liquid_water_kg_m3[:, sand_mask], axis=1) * cell_volume / 1000.0
        calculated_gas_volumes = np.full((len(times), node_count), np.nan, dtype=float)
        # Non-target reduced-order nodes retain their configured reference volume.
        calculated_gas_volumes[:] = np.asarray(gas_config.gas_volume_m3_by_node, dtype=float)
        calculated_gas_volumes[:, sand_node_index] = np.maximum(
            1e-12, moisture_config.porosity * bulk_sand_volume - liquid_volume
        )
        calculated_gas_volumes[:, cavity_node_index] = cavity_volume if volume_history is None else volume_history
        if volume_history is not None and volume_history[0] != gas_config.gas_volume_m3_by_node[cavity_node_index]:
            # Initial inventory is defined by the first supplied volume; use a
            # config copy so pV=nRT is consistent at t0.
            volumes0 = list(gas_config.gas_volume_m3_by_node)
            volumes0[cavity_node_index] = float(volume_history[0])
            gas_config_run = replace(gas_config, gas_volume_m3_by_node=tuple(volumes0))
        else:
            gas_config_run = gas_config
        latest_gas = simulate_gas_network(
            times, temperatures_for_network, source, gas_config_run,
            gas_volume_history_m3=calculated_gas_volumes,
        )
        updated_pressure = (latest_gas.pressure_pa[:, cavity_node_index]
                            * latest_gas.mole_fractions[:, cavity_node_index, water_vapour_species_index])
        # The heat/steam boundary cannot accept vapor pressure above saturation;
        # reject rather than clip a supersaturated imposed interface condition.
        saturation_pressure = _psat_if97_array(cavity_temperature)
        if np.any(updated_pressure > saturation_pressure * (1.0 + 1e-6)):
            raise ArithmeticError("Coupled cavity water-vapour pressure exceeds saturation at the supplied cavity-gas temperature; refine the cavity model or temperature history.")
        residual = float(np.max(np.abs(updated_pressure - cavity_pressure)))
        if residual <= pressure_tolerance_pa:
            cavity_pressure = updated_pressure
            # Ensure returned moisture fields used the converged boundary value.
            latest_moisture = simulate_moisture_grid_3d(
                times, hot_face_temperatures_c, sealed_moisture_config,
                cavity_vapour_pressure_pa=cavity_pressure,
                richards_config=richards_config,
            )
            initial_gas_water_kg = (float(np.sum(latest_gas.species_moles[0, :, water_vapour_species_index]))
                                    * WATER_VAPOUR_MOLAR_MASS_KG_MOL)
            final_gas_water_kg = (float(np.sum(latest_gas.species_moles[-1, :, water_vapour_species_index]))
                                  * WATER_VAPOUR_MOLAR_MASS_KG_MOL)
            vented_water_moles = sum(
                float(latest_gas.edge_species_transfer_mol[-1, edge_index, water_vapour_species_index])
                for edge_index, edge in enumerate(gas_config_run.edges)
                if edge.node_j is None
            )
            combined_water_error = (
                latest_moisture.final_water_kg - latest_moisture.initial_water_kg
                + final_gas_water_kg - initial_gas_water_kg
                + vented_water_moles * WATER_VAPOUR_MOLAR_MASS_KG_MOL
            )
            return CoupledMoistureGasResult(latest_moisture, latest_gas,
                                            cavity_pressure, iteration, residual,
                                            sand_node_index, cavity_node_index,
                                            combined_water_error)
        cavity_pressure = (relaxation * updated_pressure
                           + (1.0 - relaxation) * cavity_pressure)

    raise ArithmeticError(
        f"Cavity moisture/gas coupling did not converge in {max_outer_iterations} outer iterations; "
        f"final water-vapour pressure change was {residual:.4g} Pa. Increase iterations, reduce relaxation, or review gas conductances and timesteps."
    )
