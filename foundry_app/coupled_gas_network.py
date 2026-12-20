"""Transient ideal-gas species transport through sand, cavity, and vents.

The network uses compressible node inventories, Darcy/Forchheimer pressure-
driven edges, upwind species advection, and effective Fick diffusion. A node
may represent one porous-sand control volume or one free cavity volume. It is
an isothermal-per-node, one-way thermal-coupling component: users supply node
temperature histories and measured/fitted species source rates. It does not
calculate evaporation, condensation, binder kinetics, or melt motion itself.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import lil_matrix


R_UNIVERSAL = 8.31446261815324


@dataclass(frozen=True)
class GasSpecies:
    name: str
    molar_mass_kg_mol: float

    def validate(self) -> None:
        if not self.name.strip() or not math.isfinite(self.molar_mass_kg_mol) or self.molar_mass_kg_mol <= 0:
            raise ValueError("Every gas species needs a name and a positive finite molar mass.")


@dataclass(frozen=True)
class GasFlowEdge:
    """Connection i→j; j=None connects node i to ambient.

    `darcy_conductance_m3_pa_s` is K*A/(mu*L) for a porous path or a measured
    low-speed hydraulic conductance for a vent. The optional non-negative
    Forchheimer coefficient adds `dp = q/G + beta*q*abs(q)`. `effective_diffusivity_m2_s`
    and area/path length define binary Fick diffusion through this connection.
    """

    name: str
    node_i: int
    node_j: int | None
    darcy_conductance_m3_pa_s: float
    effective_diffusivity_m2_s: float = 0.0
    area_m2: float = 0.0
    length_m: float = 0.0
    forchheimer_coefficient_pa_s2_m6: float = 0.0
    species_transport_indices: tuple[int, ...] | None = None

    @classmethod
    def from_porous_geometry(
        cls, name: str, node_i: int, node_j: int | None, *,
        permeability_m2: float, gas_viscosity_pa_s: float,
        area_m2: float, length_m: float,
        effective_diffusivity_m2_s: float = 0.0,
        forchheimer_coefficient_pa_s2_m6: float = 0.0,
    ) -> "GasFlowEdge":
        """Build a Darcy connection with conductance K*A/(mu*L)."""
        values = (permeability_m2, gas_viscosity_pa_s, area_m2, length_m)
        if any(not math.isfinite(value) or value <= 0 for value in values):
            raise ValueError("Porous-path permeability, viscosity, area, and length must be positive and finite.")
        return cls(name, node_i, node_j,
                   permeability_m2 * area_m2 / (gas_viscosity_pa_s * length_m),
                   effective_diffusivity_m2_s, area_m2, length_m,
                   forchheimer_coefficient_pa_s2_m6)

    @classmethod
    def circular_vent(
        cls, name: str, node_i: int, node_j: int | None, *,
        diameter_m: float, length_m: float, gas_viscosity_pa_s: float,
        effective_diffusivity_m2_s: float = 0.0,
        forchheimer_coefficient_pa_s2_m6: float = 0.0,
    ) -> "GasFlowEdge":
        """Build the laminar Hagen–Poiseuille limit for a round vent tube.

        Add a measured/validated Forchheimer coefficient when inertial losses
        matter. The laminar relation alone is not a high-Reynolds vent model.
        """
        if any(not math.isfinite(value) or value <= 0
               for value in (diameter_m, length_m, gas_viscosity_pa_s)):
            raise ValueError("Vent diameter, length, and gas viscosity must be positive and finite.")
        radius = 0.5 * diameter_m
        conductance = math.pi * radius**4 / (8.0 * gas_viscosity_pa_s * length_m)
        area = math.pi * radius**2
        return cls(name, node_i, node_j, conductance,
                   effective_diffusivity_m2_s, area, length_m,
                   forchheimer_coefficient_pa_s2_m6)

    def validate(self, node_count: int, species_count: int) -> None:
        if not self.name.strip():
            raise ValueError("Each gas connection needs a name.")
        if not 0 <= self.node_i < node_count or (self.node_j is not None and not 0 <= self.node_j < node_count):
            raise ValueError(f"Gas connection {self.name!r} references a node outside the network.")
        if self.node_i == self.node_j:
            raise ValueError("A gas connection cannot connect a node to itself.")
        values = (self.darcy_conductance_m3_pa_s, self.effective_diffusivity_m2_s,
                  self.area_m2, self.length_m, self.forchheimer_coefficient_pa_s2_m6)
        if any(not math.isfinite(v) or v < 0 for v in values):
            raise ValueError(f"Gas connection {self.name!r} has a negative or non-finite transport parameter.")
        if self.darcy_conductance_m3_pa_s <= 0:
            raise ValueError(f"Gas connection {self.name!r} needs positive Darcy conductance.")
        if self.effective_diffusivity_m2_s > 0 and (self.area_m2 <= 0 or self.length_m <= 0):
            raise ValueError(f"Gas connection {self.name!r} needs positive area and length to calculate diffusion.")
        if self.species_transport_indices is not None:
            if (not self.species_transport_indices
                    or len(set(self.species_transport_indices)) != len(self.species_transport_indices)
                    or any(not isinstance(index, int) or not 0 <= index < species_count
                           for index in self.species_transport_indices)):
                raise ValueError(f"Gas connection {self.name!r} needs unique valid transported-species indices.")


@dataclass(frozen=True)
class GasNetworkConfig:
    node_names: tuple[str, ...]
    gas_volume_m3_by_node: tuple[float, ...]
    initial_temperature_k_by_node: tuple[float, ...]
    initial_pressure_pa_by_node: tuple[float, ...]
    initial_mole_fractions_by_node: tuple[tuple[float, ...], ...]
    species: tuple[GasSpecies, ...]
    edges: tuple[GasFlowEdge, ...]
    ambient_pressure_pa: float = 101325.0
    ambient_temperature_k: float = 298.15
    ambient_mole_fractions: tuple[float, ...] = ()
    max_time_step_s: float = 0.05
    max_internal_steps: int = 1_000_000

    def validate(self) -> None:
        count = len(self.node_names)
        species_count = len(self.species)
        if count < 1 or len(set(name.strip() for name in self.node_names)) != count or any(not name.strip() for name in self.node_names):
            raise ValueError("Provide unique, non-empty gas-node names.")
        if species_count < 2:
            raise ValueError("Provide at least two gas species (for example, dry air and water vapour).")
        for species in self.species:
            species.validate()
        if any(len(values) != count for values in (self.gas_volume_m3_by_node,
                                                    self.initial_temperature_k_by_node,
                                                    self.initial_pressure_pa_by_node,
                                                    self.initial_mole_fractions_by_node)):
            raise ValueError("Each gas node needs a volume, temperature, pressure, and initial composition row.")
        if len(self.ambient_mole_fractions) != species_count:
            raise ValueError("Ambient mole fractions must have one value per gas species.")
        positive = (*self.gas_volume_m3_by_node, *self.initial_temperature_k_by_node,
                    *self.initial_pressure_pa_by_node, self.ambient_pressure_pa,
                    self.ambient_temperature_k, self.max_time_step_s)
        if any(not math.isfinite(value) or value <= 0 for value in positive):
            raise ValueError("Gas volumes, temperatures, pressures, viscosity, and timestep must be positive and finite.")
        fractions = [*self.ambient_mole_fractions,
                     *(value for row in self.initial_mole_fractions_by_node for value in row)]
        if any(not math.isfinite(value) or value < 0 for value in fractions):
            raise ValueError("Gas mole fractions must be finite and non-negative.")
        if abs(sum(self.ambient_mole_fractions) - 1.0) > 1e-8:
            raise ValueError("Ambient mole fractions must sum to 1.")
        for name, row in zip(self.node_names, self.initial_mole_fractions_by_node):
            if len(row) != species_count or abs(sum(row) - 1.0) > 1e-8:
                raise ValueError(f"Initial composition for node {name!r} must have one mole fraction per species summing to 1.")
        if not isinstance(self.max_internal_steps, int) or self.max_internal_steps < 1:
            raise ValueError("Gas-network internal-step limit must be a positive integer.")
        for edge in self.edges:
            edge.validate(count, species_count)


@dataclass(frozen=True)
class GasNetworkResult:
    times_s: np.ndarray
    pressure_pa: np.ndarray  # time,node
    mole_fractions: np.ndarray  # time,node,species
    species_moles: np.ndarray  # time,node,species
    gas_volume_m3: np.ndarray  # time,node
    edge_species_transfer_mol: np.ndarray  # time,edge,species; positive i -> j/ambient
    species_balance_error_mol: np.ndarray  # species
    internal_steps: int
    config: GasNetworkConfig


def _edge_volume_flow(dp_pa: float, edge: GasFlowEdge) -> float:
    """Signed volumetric flow at upstream conditions from Darcy+Forchheimer."""
    if dp_pa == 0.0:
        return 0.0
    sign = 1.0 if dp_pa > 0 else -1.0
    magnitude = abs(dp_pa)
    conductance = edge.darcy_conductance_m3_pa_s
    beta = edge.forchheimer_coefficient_pa_s2_m6
    if beta == 0.0:
        return sign * conductance * magnitude
    # Solve beta*q² + q/G - |dp| = 0 without catastrophic cancellation.
    return sign * (2.0 * magnitude / (1.0 / conductance
                                      + math.sqrt((1.0 / conductance) ** 2 + 4.0 * beta * magnitude)))


def simulate_gas_network(
    times_s: Sequence[float],
    temperature_history_k: np.ndarray,
    species_source_molar_rate_mol_s: np.ndarray,
    config: GasNetworkConfig,
    *,
    gas_volume_history_m3: np.ndarray | None = None,
    relative_tolerance: float = 1e-7,
) -> GasNetworkResult:
    """Solve compressible species inventories on connected porous/free-flow nodes.

    Temperature shape is `(time,node)`. Source rates are constant within each
    requested interval and have shape `(time-1,node,species)`; rates may be
    negative for a component sink, but the resulting component inventory must
    remain non-negative. The ambient boundary is a fixed ideal-gas reservoir.
    Optional volume history `(time,node)` supports cavity compression from a
    measured/solver-provided melt-fill history. Porous-node gas volumes should
    remain fixed unless changing liquid saturation is coupled consistently.
    """
    config.validate()
    times = np.asarray(times_s, dtype=float)
    temp = np.asarray(temperature_history_k, dtype=float)
    source = np.asarray(species_source_molar_rate_mol_s, dtype=float)
    node_count, species_count, edge_count = len(config.node_names), len(config.species), len(config.edges)
    if times.ndim != 1 or len(times) < 2 or np.any(~np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError("Gas-network times must be finite, strictly increasing, and contain at least two samples.")
    if temp.shape != (len(times), node_count) or np.any(~np.isfinite(temp)) or np.any(temp <= 0):
        raise ValueError(f"Gas-node temperature history must have positive finite shape ({len(times)}, {node_count}) K.")
    if source.shape != (len(times) - 1, node_count, species_count) or np.any(~np.isfinite(source)):
        raise ValueError(f"Species source rates must have finite shape ({len(times)-1}, {node_count}, {species_count}) mol/s.")
    base_volumes = np.asarray(config.gas_volume_m3_by_node, dtype=float)
    volumes = (np.broadcast_to(base_volumes, (len(times), node_count)).copy()
               if gas_volume_history_m3 is None else np.asarray(gas_volume_history_m3, dtype=float))
    if volumes.shape != (len(times), node_count) or np.any(~np.isfinite(volumes)) or np.any(volumes <= 0):
        raise ValueError(f"Gas-volume history must be positive, finite, and have shape ({len(times)}, {node_count}) m³.")
    if not math.isfinite(relative_tolerance) or relative_tolerance <= 0:
        raise ValueError("Relative tolerance must be positive and finite.")

    initial_p = np.asarray(config.initial_pressure_pa_by_node, dtype=float)
    initial_x = np.asarray(config.initial_mole_fractions_by_node, dtype=float)
    initial_total = initial_p * volumes[0] / (R_UNIVERSAL * np.asarray(config.initial_temperature_k_by_node))
    initial_n = initial_total[:, None] * initial_x
    # Cache graph topology and edge parameters as NumPy arrays. The BDF
    # integrator evaluates the transport RHS many times; a Python loop over
    # every connection made even modest multi-region networks unnecessarily
    # expensive.
    edge_i = np.asarray([edge.node_i for edge in config.edges], dtype=np.int64)
    edge_j = np.asarray([-1 if edge.node_j is None else edge.node_j
                         for edge in config.edges], dtype=np.int64)
    edge_conductance = np.asarray([edge.darcy_conductance_m3_pa_s
                                   for edge in config.edges], dtype=float)
    edge_forchheimer = np.asarray([edge.forchheimer_coefficient_pa_s2_m6
                                   for edge in config.edges], dtype=float)
    edge_diffusion = np.asarray([
        edge.effective_diffusivity_m2_s * edge.area_m2 / edge.length_m
        if edge.effective_diffusivity_m2_s > 0 else 0.0
        for edge in config.edges], dtype=float)
    edge_species_enabled = np.ones((edge_count, species_count), dtype=bool)
    for edge_index, edge in enumerate(config.edges):
        if edge.species_transport_indices is not None:
            edge_species_enabled[edge_index, :] = False
            edge_species_enabled[edge_index, list(edge.species_transport_indices)] = True
    safe_j = np.where(edge_j >= 0, edge_j, 0)
    ambient_j = edge_j < 0
    ambient_x = np.asarray(config.ambient_mole_fractions, dtype=float)
    state_size = node_count * species_count + edge_count * species_count
    y0 = np.zeros(state_size, dtype=float)
    y0[:node_count * species_count] = initial_n.ravel()
    sparsity = lil_matrix((state_size, state_size), dtype=np.int8)
    for edge_index, edge in enumerate(config.edges):
        nodes = [edge.node_i] + ([] if edge.node_j is None else [edge.node_j])
        cols = [node * species_count + sp for node in nodes for sp in range(species_count)]
        for node in nodes:
            rows = [node * species_count + sp for sp in range(species_count)]
            for row in rows:
                sparsity[row, cols] = 1
        tracker_base = node_count * species_count + edge_index * species_count
        for sp in range(species_count):
            sparsity[tracker_base + sp, cols] = 1
    for node in range(node_count):
        cols = list(range(node * species_count, (node + 1) * species_count))
        for sp in range(species_count):
            sparsity[node * species_count + sp, cols] = 1
    cumulative_species_source = np.sum(source * np.diff(times)[:, None, None], axis=(0, 1))

    def evaluate(t: float, state: np.ndarray, segment: int):
        amounts = np.maximum(0.0, state[:node_count * species_count].reshape(node_count, species_count))
        interval_fraction = (t - times[segment]) / (times[segment + 1] - times[segment])
        temperature = temp[segment] + interval_fraction * (temp[segment + 1] - temp[segment])
        node_volume = volumes[segment] + interval_fraction * (volumes[segment + 1] - volumes[segment])
        totals = np.maximum(np.sum(amounts, axis=1), 1e-30)
        fractions = amounts / totals[:, None]
        pressures = totals * R_UNIVERSAL * temperature / node_volume
        derivative = np.zeros_like(amounts)
        derivative += source[segment]
        edge_fluxes = np.zeros((edge_count, species_count), dtype=float)
        if edge_count:
            p_i = pressures[edge_i]
            t_i = temperature[edge_i]
            p_j = np.where(ambient_j, config.ambient_pressure_pa, pressures[safe_j])
            t_j = np.where(ambient_j, config.ambient_temperature_k, temperature[safe_j])
            delta_p = p_i - p_j

            # Vector form of the Darcy–Forchheimer quadratic. The expression
            # is cancellation-safe and reduces exactly to q = G*dp when beta=0.
            inverse_g = 1.0 / edge_conductance
            q = (2.0 * delta_p /
                 (inverse_g + np.sqrt(inverse_g * inverse_g
                                      + 4.0 * edge_forchheimer * np.abs(delta_p))))
            mean_temperature = 0.5 * (t_i + t_j)
            mean_pressure = 0.5 * (p_i + p_j)
            molar_flow = q * mean_pressure / (R_UNIVERSAL * mean_temperature)

            # Add one synthetic ambient composition row to make upstream
            # composition and diffusion endpoint selection vectorized.
            extended_x = np.vstack((fractions, ambient_x))
            j_for_composition = np.where(ambient_j, node_count, edge_j)
            x_i = fractions[edge_i]
            x_j = extended_x[j_for_composition]
            upstream_x = np.where((q >= 0.0)[:, None], x_i, x_j)
            advective = molar_flow[:, None] * upstream_x

            c_i = p_i / (R_UNIVERSAL * t_i)
            c_j = p_j / (R_UNIVERSAL * t_j)
            diffusive = (edge_diffusion[:, None] * 0.5 * (c_i + c_j)[:, None]
                         * (x_i - x_j))
            edge_fluxes = np.where(edge_species_enabled, advective + diffusive, 0.0)
            np.add.at(derivative, edge_i, -edge_fluxes)
            internal = ~ambient_j
            np.add.at(derivative, edge_j[internal], edge_fluxes[internal])
        trackers = edge_fluxes.ravel() if edge_count else np.empty(0)
        return np.concatenate((derivative.ravel(), trackers))

    segment_solutions = []
    current = y0
    total_steps = 0
    output_states = [current.copy()]
    for segment, duration in enumerate(np.diff(times)):
        t0, t1 = float(times[segment]), float(times[segment + 1])
        sol = solve_ivp(
            lambda t, state: evaluate(t, state, segment), (t0, t1), current,
            method="BDF", max_step=min(float(duration), config.max_time_step_s),
            rtol=relative_tolerance, atol=1e-14,
            jac_sparsity=sparsity.tocsc(),
        )
        if not sol.success:
            raise ArithmeticError(f"Gas-network solve failed in interval {segment}: {sol.message}")
        total_steps += max(0, len(sol.t) - 1)
        if total_steps > config.max_internal_steps:
            raise ValueError(f"Gas-network solve exceeded {config.max_internal_steps:,} steps; increase max timestep or shorten the input history.")
        current = sol.y[:, -1]
        species_state = current[:node_count * species_count].reshape(node_count, species_count)
        if np.any(species_state < -1e-10):
            raise ArithmeticError("Gas transport depleted a species below zero; reduce the timestep or revise the source/sink history.")
        current[:node_count * species_count] = np.maximum(species_state, 0.0).ravel()
        output_states.append(current.copy())

    full_states = np.asarray(output_states)
    amounts = full_states[:, :node_count * species_count].reshape(len(times), node_count, species_count)
    total_moles = np.sum(amounts, axis=2)
    pressure = total_moles * R_UNIVERSAL * temp / volumes
    fractions = amounts / np.maximum(total_moles[:, :, None], 1e-30)
    edge_transfer = full_states[:, node_count * species_count:].reshape(len(times), edge_count, species_count)
    final_external = np.sum(edge_transfer[-1, [idx for idx, edge in enumerate(config.edges) if edge.node_j is None]], axis=0) if any(edge.node_j is None for edge in config.edges) else np.zeros(species_count)
    final_inventory_change = np.sum(amounts[-1] - amounts[0], axis=0)
    balance_error = final_inventory_change + final_external - cumulative_species_source
    return GasNetworkResult(times.copy(), pressure, fractions, amounts, volumes, edge_transfer,
                            balance_error, total_steps, config)


def add_moisture_phase_sources(
    moisture_result,
    cell_node_ids: Sequence[int],
    node_count: int,
    water_species_index: int,
    species_count: int,
) -> np.ndarray:
    """Map 3D model interval evaporation-minus-condensation to gas-node mol/s.

    `cell_node_ids` has one value per flattened `(z,y,x)` grid cell. Use -1
    for cavity/non-gas cells; sand-cell IDs must map to valid gas nodes. This
    adapter transfers the moisture solver's existing local phase source terms;
    it does not feed gas pressure back into those terms yet.
    """
    mapping = np.asarray(cell_node_ids, dtype=np.int64)
    if mapping.shape != (int(np.prod(moisture_result.grid_shape)),):
        raise ValueError("Cell-to-node map must have one entry per flattened moisture-grid cell.")
    sand = np.asarray(moisture_result.sand_mask, dtype=bool).ravel()
    if np.any(mapping[sand] < 0) or np.any(mapping[sand] >= node_count):
        raise ValueError("Every sand cell must map to a valid gas node.")
    if not 0 <= water_species_index < species_count:
        raise ValueError("Water-vapour species index is outside the gas species table.")
    if len(moisture_result.times_s) < 2:
        raise ValueError("Moisture result needs at least two time samples.")
    volume = np.prod([length / count for length, count in zip(
        moisture_result.lengths_m, (moisture_result.grid_shape[2],
                                   moisture_result.grid_shape[1],
                                   moisture_result.grid_shape[0]))])
    molar_mass = 0.01801528  # kg/mol, water
    rates = np.zeros((len(moisture_result.times_s) - 1, node_count, species_count), dtype=float)
    for interval in range(len(moisture_result.times_s) - 1):
        mass_rate = (moisture_result.evaporation_kg_m3_s[interval + 1]
                     - moisture_result.condensation_kg_m3_s[interval + 1]).ravel()
        np.add.at(rates[interval, :, water_species_index], mapping[sand],
                  mass_rate[sand] * volume / molar_mass)
    return rates


def add_binder_sources(
    binder_result,
    binder_cell_node_ids: Sequence[int],
    node_count: int,
    species_index_by_reaction: dict[str, int],
    species_count: int,
) -> np.ndarray:
    """Map fitted binder reaction gas mass rates into network species mol/s."""
    mapping = np.asarray(binder_cell_node_ids, dtype=np.int64)
    mass_rates = np.asarray(binder_result.gas_mass_rate_kg_s_by_reaction_cell, dtype=float)
    if mass_rates.ndim != 3 or mass_rates.shape[2] != mapping.size:
        raise ValueError("Binder cell-to-node map must match the binder result cell count.")
    if np.any(mapping < 0) or np.any(mapping >= node_count):
        raise ValueError("Every binder cell must map to a valid gas node.")
    if set(binder_result.reaction_names) != set(species_index_by_reaction):
        raise ValueError("Map every binder reaction name to exactly one gas species index.")
    rates = np.zeros((mass_rates.shape[0], node_count, species_count), dtype=float)
    for reaction, name in enumerate(binder_result.reaction_names):
        species = species_index_by_reaction[name]
        if not 0 <= species < species_count:
            raise ValueError(f"Gas species index for binder reaction {name!r} is outside the species table.")
        molar_mass = float(binder_result.gas_molar_masses_kg_mol[reaction])
        interval_ids = np.arange(mass_rates.shape[0], dtype=np.int64)[:, None]
        np.add.at(rates[:, :, species], (interval_ids, mapping[None, :]),
                  mass_rates[:, reaction, :] / molar_mass)
    return rates
