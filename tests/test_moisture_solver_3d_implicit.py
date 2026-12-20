from __future__ import annotations

import unittest

import numpy as np

from foundry_app.moisture_solver_3d import (
    MoistureGrid3DConfig,
    integrate_moisture_regions,
    simulate_moisture_grid_3d,
)


def _config(**changes) -> MoistureGrid3DConfig:
    values = dict(
        length_x_m=0.04,
        length_y_m=0.04,
        length_z_m=0.04,
        cells_x=4,
        cells_y=4,
        cells_z=4,
        dry_bulk_density_kg_m3=1550.0,
        sand_cp_j_kgk=917.0,
        sand_k_w_mk=0.5,
        porosity=0.38,
        intrinsic_permeability_m2=1e-11,
        initial_moisture_kg_per_kg_dry_sand=0.03,
        initial_temperature_c=25.0,
        ambient_temperature_c=25.0,
        ambient_relative_humidity=0.5,
        hot_face_contact_w_m2k=500.0,
        outside_heat_transfer_w_m2k=10.0,
        max_time_step_s=0.01,
        max_steps=100,
    )
    values.update(changes)
    return MoistureGrid3DConfig(**values)


class ImplicitMoistureGridTests(unittest.TestCase):
    def test_isothermal_closed_grid_is_stationary_and_conservative(self):
        cfg = _config(
            intrinsic_permeability_m2=0.0,
            initial_moisture_kg_per_kg_dry_sand=0.0,
            open_vapour_faces=(),
        )
        result = simulate_moisture_grid_3d([0.0, 0.02], [25.0, 25.0], cfg)
        self.assertEqual(result.internal_steps, 2)
        self.assertLess(float(np.max(np.abs(result.temperature_c[-1] - 25.0))), 1e-7)
        self.assertAlmostEqual(result.water_balance_error_kg, 0.0, delta=1e-12)
        self.assertAlmostEqual(result.energy_balance_error_j, 0.0, delta=1e-6)

    def test_high_permeability_hot_face_run_closes_water_and_energy_ledgers(self):
        cfg = _config(
            intrinsic_permeability_m2=1e-8,
            permeability_xyz_m2=(1e-8, 1e-9, 1e-10),
            max_time_step_s=0.01,
            open_vapour_faces=("x_max",),
        )
        result = simulate_moisture_grid_3d([0.0, 0.02], [25.0, 300.0], cfg)
        self.assertEqual(result.internal_steps, 2)
        self.assertEqual(result.rejected_transport_trials, 0)
        self.assertAlmostEqual(result.water_balance_error_kg, 0.0, delta=1e-9)
        self.assertAlmostEqual(result.energy_balance_error_j, 0.0, delta=0.1)
        self.assertTrue(np.all(result.vapour_water_kg_m3[:, result.sand_mask] >= 0.0))
        region_row = next(
            row for row in integrate_moisture_regions(
                result, {"whole mould": (0.0, 0.04, 0.0, 0.04, 0.0, 0.04)})
            if row["region"] == "whole mould" and row["time_s"] == 0.02
        )
        cell_volume = (0.04 / 4) ** 3
        liquid_loss_kg = float(np.sum(
            (result.liquid_water_kg_m3[0] - result.liquid_water_kg_m3[-1])[result.sand_mask]
        ) * cell_volume)
        self.assertAlmostEqual(region_row["net_phase_transfer_interval_kg"], liquid_loss_kg, delta=1e-10)

    def test_voxel_cavity_runs_with_closed_gas_interface(self):
        cfg = _config(
            cavity_bounds_m=(0.01, 0.03, 0.01, 0.03, 0.01, 0.03),
            open_vapour_faces=(),
        )
        result = simulate_moisture_grid_3d([0.0, 0.01], [25.0, 25.0], cfg)
        self.assertGreater(int((~result.sand_mask).sum()), 0)
        self.assertAlmostEqual(result.water_balance_error_kg, 0.0, delta=1e-10)
        self.assertAlmostEqual(result.energy_balance_error_j, 0.0, delta=1e-5)


if __name__ == "__main__":
    unittest.main()
