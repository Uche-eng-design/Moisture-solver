from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from foundry_app.simulation_data import (
    dataset_from_moisture_result,
    load_npz_simulation,
    save_moisture_result_npz,
)


class SimulationDataTests(unittest.TestCase):
    class FakeResult:
        times_s = np.array([0.0, 1.0])
        lengths_m = (0.02, 0.02, 0.02)
        grid_shape = (2, 2, 2)
        sand_mask = np.ones(grid_shape, dtype=bool)

        def __init__(self):
            self.sand_mask = self.sand_mask.copy()
            self.sand_mask[:, 0, 0] = False
            self.temperature_c = np.full((2,) + self.grid_shape, 300.0)
            self.liquid_water_kg_m3 = np.full((2,) + self.grid_shape, 50.0)
            self.vapour_water_kg_m3 = np.full((2,) + self.grid_shape, 0.02)
            self.vapour_partial_pressure_pa = np.full((2,) + self.grid_shape, 2000.0)
            for field in (self.temperature_c, self.liquid_water_kg_m3,
                          self.vapour_water_kg_m3, self.vapour_partial_pressure_pa):
                field[:, ~self.sand_mask] = np.nan
            self.evaporation_kg_m3_s = np.zeros_like(self.temperature_c)
            self.condensation_kg_m3_s = np.zeros_like(self.temperature_c)

    def test_in_memory_result_exposes_steam_only_fields_and_provenance(self):
        dataset = dataset_from_moisture_result(self.FakeResult())
        self.assertIn("steam_reference_volume_cm3_per_cell", dataset.fields)
        self.assertIn("vapour_partial_pressure_pa", dataset.fields)
        self.assertTrue(np.all(np.isnan(dataset.fields["temperature_c"][:, ~dataset.sand_mask])))
        self.assertTrue(any(check.name == "Binder gas inventory" and check.status == "unavailable"
                            for check in dataset.checks))
        self.assertTrue(any(check.name == "Total gas pressure" and check.status == "unavailable"
                            for check in dataset.checks))

    def test_saved_archive_round_trips_and_derives_reference_steam_volume(self):
        result = self.FakeResult()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fields.npz"
            save_moisture_result_npz(result, path)
            progress = []
            dataset = load_npz_simulation(path, lambda name, status: progress.append((name, status)))
        self.assertEqual(dataset.grid_shape, (2, 2, 2))
        self.assertEqual(dataset.lengths_xyz_m, (0.02, 0.02, 0.02))
        self.assertIn("steam_reference_volume_cm3_per_cell", dataset.fields)
        expected = 0.02 * (0.02 * 0.02 * 0.02 / 8) / 0.01801528 * 8.31446261815324 * 273.15 / 101325 * 1e6
        self.assertAlmostEqual(float(dataset.fields["steam_reference_volume_cm3_per_cell"][0, 1, 1, 1]), expected)
        self.assertIn(("Temperature", "passed"), progress)
        self.assertTrue(any(check.name == "Gas species inventory" and check.status == "unavailable"
                            for check in dataset.checks))

    def test_bad_field_shape_is_reported_without_blocking_other_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "partial.npz"
            np.savez(path, times_s=np.array([0.0, 1.0]), sand_mask=np.ones((2, 2, 2), dtype=bool),
                     temperature_c=np.zeros((2, 2, 2, 3)),
                     liquid_water_kg_m3=np.ones((2, 2, 2)))
            dataset = load_npz_simulation(path)
        self.assertNotIn("temperature_c", dataset.fields)
        self.assertIn("liquid_water_kg_m3", dataset.fields)
        failed = [check for check in dataset.checks if check.name == "Temperature"]
        self.assertEqual(failed[0].status, "failed")

    def test_unsupported_archive_without_times_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.npz"
            np.savez(path, temperature_c=np.zeros((1, 2, 2, 2)))
            with self.assertRaisesRegex(ValueError, "no times_s"):
                load_npz_simulation(path)


if __name__ == "__main__":
    unittest.main()
