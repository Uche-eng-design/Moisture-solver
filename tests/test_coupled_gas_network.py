from __future__ import annotations

import unittest
from types import SimpleNamespace

import numpy as np

from foundry_app.coupled_gas_network import (
    GasFlowEdge,
    GasNetworkConfig,
    GasSpecies,
    _edge_volume_flow,
    add_binder_sources,
    add_moisture_phase_sources,
    simulate_gas_network,
)


class CoupledGasNetworkTests(unittest.TestCase):
    def config(self):
        return GasNetworkConfig(
            node_names=("sand", "cavity"),
            gas_volume_m3_by_node=(1e-5, 1e-5),
            initial_temperature_k_by_node=(300.0, 300.0),
            initial_pressure_pa_by_node=(101325.0, 101325.0),
            initial_mole_fractions_by_node=((0.99, 0.01), (0.99, 0.01)),
            species=(GasSpecies("dry air", 0.028965),
                     GasSpecies("water vapour", 0.01801528)),
            edges=(
                GasFlowEdge("sand to cavity", 0, 1, 1e-10,
                            effective_diffusivity_m2_s=1e-5,
                            area_m2=1e-4, length_m=0.01),
                GasFlowEdge("cavity vent", 1, None, 1e-10),
            ),
            ambient_mole_fractions=(1.0, 0.0),
            max_time_step_s=0.01,
        )

    def test_source_drives_dynamic_pressure_species_and_vent_flow(self):
        cfg = self.config()
        times = np.array([0.0, 0.5, 1.0])
        temperature = np.full((3, 2), 300.0)
        source = np.zeros((2, 2, 2))
        source[0, 0, 1] = 1e-5  # mol/s water vapour in sand
        result = simulate_gas_network(times, temperature, source, cfg)
        self.assertGreater(result.pressure_pa[-1, 0], cfg.initial_pressure_pa_by_node[0])
        self.assertGreater(result.edge_species_transfer_mol[-1, 1, 1], 0.0)
        self.assertGreater(result.mole_fractions[-1, 0, 1], result.mole_fractions[0, 0, 1])
        np.testing.assert_allclose(result.species_balance_error_mol, 0.0, atol=1e-8)

    def test_forchheimer_resistance_reduces_flow(self):
        darcy = GasFlowEdge("darcy", 0, 1, 1e-8)
        nonlinear = GasFlowEdge("nonlinear", 0, 1, 1e-8,
                                forchheimer_coefficient_pa_s2_m6=1e10)
        self.assertGreater(_edge_volume_flow(1000.0, darcy),
                           _edge_volume_flow(1000.0, nonlinear))
        self.assertLess(_edge_volume_flow(-1000.0, nonlinear), 0.0)

    def test_closed_vessel_pressure_matches_ideal_gas_inventory(self):
        cfg = self.config()
        cfg = GasNetworkConfig(**{
            **cfg.__dict__,
            "edges": (GasFlowEdge("closed internal link", 0, 1, 1e-10),),
        })
        times = np.array([0.0, 1.0])
        temperature = np.full((2, 2), 300.0)
        source = np.zeros((1, 2, 2))
        source[0, :, 1] = 1e-7
        result = simulate_gas_network(times, temperature, source, cfg)
        expected = cfg.initial_pressure_pa_by_node[0] + 1e-7 * 8.31446261815324 * 300.0 / 1e-5
        np.testing.assert_allclose(result.pressure_pa[-1], expected, rtol=2e-7)
        np.testing.assert_allclose(result.species_balance_error_mol, 0.0, atol=1e-10)

    def test_cavity_volume_history_compresses_gas_pressure(self):
        cfg = GasNetworkConfig(
            node_names=("cavity",), gas_volume_m3_by_node=(1e-4,),
            initial_temperature_k_by_node=(300.0,), initial_pressure_pa_by_node=(101325.0,),
            initial_mole_fractions_by_node=((0.99, 0.01),),
            species=(GasSpecies("dry air", 0.028965), GasSpecies("water vapour", 0.01801528)),
            edges=(), ambient_mole_fractions=(1.0, 0.0),
        )
        result = simulate_gas_network(
            [0.0, 1.0], np.full((2, 1), 300.0), np.zeros((1, 1, 2)), cfg,
            gas_volume_history_m3=np.array([[1e-4], [5e-5]]),
        )
        self.assertAlmostEqual(result.pressure_pa[-1, 0] / result.pressure_pa[0, 0], 2.0, delta=1e-8)
        np.testing.assert_allclose(result.species_balance_error_mol, 0.0, atol=1e-10)

    def test_edge_can_transport_only_selected_species(self):
        cfg = GasNetworkConfig(
            node_names=("sand", "cavity"), gas_volume_m3_by_node=(1e-5, 1e-5),
            initial_temperature_k_by_node=(300.0, 300.0),
            initial_pressure_pa_by_node=(102000.0, 101325.0),
            initial_mole_fractions_by_node=((1.0, 0.0), (0.99, 0.01)),
            species=(GasSpecies("dry air", 0.028965),
                     GasSpecies("water vapour", 0.01801528)),
            edges=(GasFlowEdge("dry-air-only path", 0, 1, 1e-10,
                               effective_diffusivity_m2_s=1e-5,
                               area_m2=1e-4, length_m=0.01,
                               species_transport_indices=(0,)),),
            ambient_mole_fractions=(1.0, 0.0), max_time_step_s=0.01,
        )
        result = simulate_gas_network(
            [0.0, 0.1], np.full((2, 2), 300.0), np.zeros((1, 2, 2)), cfg)
        np.testing.assert_array_equal(result.edge_species_transfer_mol[:, 0, 1], 0.0)
        self.assertGreater(result.edge_species_transfer_mol[-1, 0, 0], 0.0)
        np.testing.assert_allclose(result.species_balance_error_mol, 0.0, atol=1e-10)

    def test_rejects_mismatched_source_shapes(self):
        cfg = self.config()
        with self.assertRaisesRegex(ValueError, "Species source rates"):
            simulate_gas_network([0.0, 1.0], np.full((2, 2), 300.0),
                                 np.zeros((1, 1, 2)), cfg)

    def test_moisture_and_binder_adapters_preserve_species_molar_rates(self):
        moisture = SimpleNamespace(
            grid_shape=(1, 1, 2), lengths_m=(0.02, 0.01, 0.01),
            sand_mask=np.ones((1, 1, 2), dtype=bool), times_s=np.array([0.0, 1.0]),
            evaporation_kg_m3_s=np.array([[[[0.0, 0.0]]], [[[1.0, 2.0]]]]),
            condensation_kg_m3_s=np.zeros((2, 1, 1, 2)),
        )
        vapor_source = add_moisture_phase_sources(
            moisture, [0, 1], node_count=2, water_species_index=1, species_count=2)
        expected = np.array([1.0, 2.0]) * 1e-6 / 0.01801528
        np.testing.assert_allclose(vapor_source[0, :, 1], expected)
        binder = SimpleNamespace(
            gas_mass_rate_kg_s_by_reaction_cell=np.array([[[2e-6, 4e-6]]]),
            reaction_names=("CO2-release",),
            gas_molar_masses_kg_mol=np.array([0.04401]),
        )
        binder_source = add_binder_sources(
            binder, [0, 1], node_count=2,
            species_index_by_reaction={"CO2-release": 0}, species_count=2)
        np.testing.assert_allclose(binder_source[0, :, 0],
                                   np.array([2e-6, 4e-6]) / 0.04401)


if __name__ == "__main__":
    unittest.main()
