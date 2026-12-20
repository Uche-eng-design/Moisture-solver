from __future__ import annotations

import unittest
from dataclasses import replace

import numpy as np

from foundry_app.coupled_gas_network import GasFlowEdge, GasNetworkConfig, GasSpecies
from foundry_app.binder_kinetics import BinderReaction
from foundry_app.coupled_moisture_gas import simulate_coupled_moisture_gas
from foundry_app.moisture_solver_3d import MoistureGrid3DConfig, _psat_if97_array


class CoupledMoistureGasTests(unittest.TestCase):
    def _small_coupled_case(self, species, compositions, ambient_composition, sand_edge_indices):
        temp_k = 298.15
        moisture = MoistureGrid3DConfig(
            length_x_m=1.0, length_y_m=1.0, length_z_m=1.0,
            cells_x=2, cells_y=2, cells_z=2,
            dry_bulk_density_kg_m3=1550.0, sand_cp_j_kgk=900.0,
            sand_k_w_mk=0.5, porosity=0.38, intrinsic_permeability_m2=1e-12,
            initial_moisture_kg_per_kg_dry_sand=0.0,
            initial_temperature_c=25.0, ambient_temperature_c=25.0,
            ambient_relative_humidity=0.5, hot_face_contact_w_m2k=100.0,
            outside_heat_transfer_w_m2k=10.0, max_time_step_s=0.05,
            cavity_bounds_m=(0.2, 0.4, 0.2, 0.4, 0.2, 0.4),
        )
        gas = GasNetworkConfig(
            node_names=("sand aggregate", "cavity"),
            gas_volume_m3_by_node=(7 * 0.125 * moisture.porosity, 0.125),
            initial_temperature_k_by_node=(temp_k, temp_k),
            initial_pressure_pa_by_node=(101325.0, 101325.0),
            initial_mole_fractions_by_node=compositions,
            species=species,
            edges=(GasFlowEdge("sand-cavity", 0, 1, 1e-10,
                               species_transport_indices=sand_edge_indices),
                   GasFlowEdge("cavity-vent", 1, None, 1e-10)),
            ambient_pressure_pa=101325.0, ambient_temperature_k=temp_k,
            ambient_mole_fractions=ambient_composition, max_time_step_s=0.05,
        )
        return moisture, gas

    def test_cavity_pressure_iteration_closes_at_ambient_equilibrium(self):
        temp_k = 298.15
        p_water = 0.5 * float(_psat_if97_array(np.asarray(temp_k)))
        x_water = p_water / 101325.0
        composition = (1.0 - x_water, x_water)
        moisture = MoistureGrid3DConfig(
            length_x_m=1.0, length_y_m=1.0, length_z_m=1.0,
            cells_x=2, cells_y=2, cells_z=2,
            dry_bulk_density_kg_m3=1550.0, sand_cp_j_kgk=900.0,
            sand_k_w_mk=0.5, porosity=0.38,
            intrinsic_permeability_m2=1e-12,
            initial_moisture_kg_per_kg_dry_sand=0.0,
            initial_temperature_c=25.0, ambient_temperature_c=25.0,
            ambient_relative_humidity=0.5, hot_face_contact_w_m2k=100.0,
            outside_heat_transfer_w_m2k=10.0, max_time_step_s=0.05,
            cavity_bounds_m=(0.2, 0.4, 0.2, 0.4, 0.2, 0.4),
        )
        # Cell-centre rasterization makes one voxel a cavity for a 2x2x2 grid.
        cell_volume = 1.0 / 8.0
        cavity_volume = cell_volume
        sand_volume = 7 * cell_volume
        sand_gas_volume = moisture.porosity * sand_volume
        gas = GasNetworkConfig(
            node_names=("sand aggregate", "cavity"),
            gas_volume_m3_by_node=(sand_gas_volume, cavity_volume),
            initial_temperature_k_by_node=(temp_k, temp_k),
            initial_pressure_pa_by_node=(101325.0, 101325.0),
            initial_mole_fractions_by_node=(composition, composition),
            species=(GasSpecies("dry air", 0.028965),
                     GasSpecies("water vapour", 0.01801528)),
            edges=(GasFlowEdge("sand-cavity", 0, 1, 1e-10),
                   GasFlowEdge("cavity-vent", 1, None, 1e-10)),
            ambient_pressure_pa=101325.0, ambient_temperature_k=temp_k,
            ambient_mole_fractions=composition, max_time_step_s=0.05,
        )
        result = simulate_coupled_moisture_gas(
            [0.0, 0.1], np.array([25.0, 25.0]), moisture, gas,
            np.full(2, temp_k), sand_node_index=0, cavity_node_index=1,
            water_vapour_species_index=1,
        )
        self.assertEqual(result.outer_iterations, 1)
        self.assertLessEqual(result.pressure_residual_pa, 5.0)
        np.testing.assert_allclose(result.cavity_water_vapour_pressure_pa, p_water, atol=5.0)
        self.assertAlmostEqual(result.moisture.water_balance_error_kg, 0.0, delta=1e-8)

    def test_fitted_binder_gas_source_enters_reduced_network(self):
        temp_k = 298.15
        p_water = 0.5 * float(_psat_if97_array(np.asarray(temp_k)))
        x_water = p_water / 101325.0
        ambient = (1.0 - x_water, x_water, 0.0)
        moisture, gas = self._small_coupled_case(
            (GasSpecies("dry air", 0.028965),
             GasSpecies("water vapour", 0.01801528),
             GasSpecies("lumped binder product", 0.04401)),
            ((1.0, 0.0, 0.0), ambient), ambient, (0, 2),
        )
        gas = replace(gas, edges=(
            GasFlowEdge("sand-cavity", 0, 1, 1e-6, species_transport_indices=(0, 2)),
            GasFlowEdge("cavity-vent", 1, None, 1e-6),
        ))
        reaction = BinderReaction("test binder", 1e6, 1000.0, 0.5, 0.04401)
        result = simulate_coupled_moisture_gas(
            [0.0, 0.1, 1.0], np.array([25.0, 25.0, 25.0]), moisture, gas,
            np.full(3, temp_k), sand_node_index=0, cavity_node_index=1,
            water_vapour_species_index=1, binder_reaction=reaction,
            binder_total_mass_kg=0.001, binder_gas_species_index=2,
        )
        self.assertGreater(result.gas.species_moles[-1, 0, 2], 0.0)
        self.assertGreater(result.gas.edge_species_transfer_mol[-1, 1, 2], 0.0)
        np.testing.assert_allclose(result.gas.species_balance_error_mol, 0.0, atol=1e-8)
        self.assertAlmostEqual(result.combined_water_balance_error_kg, 0.0, delta=1e-8)


if __name__ == "__main__":
    unittest.main()
