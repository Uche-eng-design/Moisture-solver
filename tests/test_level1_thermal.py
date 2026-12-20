import unittest
import csv
import tempfile
from pathlib import Path

import numpy as np

from foundry_app.level1_thermal import (
    LevelOneConfig, SurfaceTriangle, run_level_one, triangle_area_and_centroid,
)


class LevelOneThermalTests(unittest.TestCase):
    def setUp(self):
        self.nodes = {"a": (0.0, 0.0, 0.0), "b": (1.0, 0.0, 0.0), "c": (0.0, 1.0, 0.0)}
        self.triangles = (SurfaceTriangle("e1", "front", ("a", "b", "c")),)

    def test_triangle_facet_area_is_exact_from_vertices(self):
        area, centroid = triangle_area_and_centroid(self.nodes, self.triangles[0])
        self.assertAlmostEqual(area, 0.5)
        np.testing.assert_allclose(centroid, (1 / 3, 1 / 3, 0.0))

    def test_dry_conduction_stays_nonnegative_and_closes_energy(self):
        times = np.array([0.0, 0.1, 0.2])
        history = {node: {0.0: 25.0, 0.1: 80.0, 0.2: 80.0} for node in self.nodes}
        config = LevelOneConfig(
            dry_density_kg_m3=1600, sand_cp_j_kgk=800,
            conductivity_wet_w_mk=0.8, conductivity_dry_w_mk=0.8,
            mobile_water_kg_per_kg_dry=0, initial_sand_temperature_c=25,
            ambient_temperature_c=25, depth_m=0.02, cells=8,
            max_internal_step_s=0.05,
        )
        result = run_level_one(self.nodes, self.triangles, times, history, config)
        self.assertTrue(np.all(result.steam_rate_kg_s == 0))
        self.assertGreater(np.max(result.final_temperature_c), 25)
        self.assertLess(abs(result.energy_residual_j), 1e-6)

    def test_evaporation_is_limited_by_initial_mobile_water(self):
        times = np.array([0.0, 30.0, 60.0])
        history = {node: {0.0: 25.0, 30.0: 300.0, 60.0: 300.0} for node in self.nodes}
        water = 0.01
        config = LevelOneConfig(
            dry_density_kg_m3=1600, sand_cp_j_kgk=800,
            conductivity_wet_w_mk=0.8, conductivity_dry_w_mk=0.5,
            mobile_water_kg_per_kg_dry=water, initial_sand_temperature_c=25,
            ambient_temperature_c=25, depth_m=0.02, cells=5,
            max_internal_step_s=0.05,
        )
        result = run_level_one(self.nodes, self.triangles, times, history, config)
        total_water_inventory = 1600 * 0.02 * water * 0.5
        self.assertGreater(result.cumulative_steam_kg[-1, 0], 0)
        self.assertLessEqual(result.cumulative_steam_kg[-1, 0], total_water_inventory + 1e-12)
        self.assertGreaterEqual(float(np.min(result.steam_rate_kg_s)), 0)
        self.assertAlmostEqual(float(np.sum(result.areas_m2)), 0.5)

    def test_region_rate_sums_surface_element_rates(self):
        nodes = dict(self.nodes)
        nodes.update({"d": (0.0, 0.0, 1.0), "e": (1.0, 0.0, 1.0), "f": (0.0, 1.0, 1.0)})
        triangles = (
            SurfaceTriangle("e1", "A", ("a", "b", "c")),
            SurfaceTriangle("e2", "B", ("d", "e", "f")),
        )
        times = np.array([0.0, 0.1])
        history = {node: {0.0: 25.0, 0.1: 25.0} for node in nodes}
        config = LevelOneConfig(1600, 800, 0.8, 0.8, 0.0, 25, 25, 0.02, 3)
        result = run_level_one(nodes, triangles, times, history, config)
        np.testing.assert_allclose(result.region_rates()["A"], result.steam_rate_kg_s[:, 0])
        np.testing.assert_allclose(result.region_rates()["B"], result.steam_rate_kg_s[:, 1])

    def test_csv_inputs_round_trip_the_level_one_mesh_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nodes_path = root / "nodes.csv"
            with nodes_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("node_id", "x_m", "y_m", "z_m"))
                for node_id, xyz in self.nodes.items():
                    writer.writerow((node_id, *xyz))
            triangles_path = root / "triangles.csv"
            with triangles_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("element_id", "region_id", "node1_id", "node2_id", "node3_id"))
                writer.writerow(("e1", "front", *self.triangles[0].node_ids))
            temperature_path = root / "temperature.csv"
            with temperature_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("node_id", "time_s", "temperature_c"))
                for node_id in self.nodes:
                    writer.writerow((node_id, 0, 25))
                    writer.writerow((node_id, 1, 25))

            from foundry_app.level1_thermal import (
                read_nodes_csv, read_nodal_temperature_csv, read_triangles_csv,
            )

            parsed_nodes = read_nodes_csv(nodes_path)
            parsed_triangles = read_triangles_csv(triangles_path)
            times, temperatures = read_nodal_temperature_csv(temperature_path)
            result = run_level_one(parsed_nodes, parsed_triangles, times, temperatures,
                                   LevelOneConfig(1600, 800, 0.8, 0.8, 0, 25, 25, 0.02, 3))
            self.assertAlmostEqual(float(np.sum(result.areas_m2)), 0.5)


if __name__ == "__main__":
    unittest.main()
