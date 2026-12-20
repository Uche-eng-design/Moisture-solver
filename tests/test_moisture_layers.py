from __future__ import annotations

import unittest
from types import SimpleNamespace

import numpy as np

from foundry_app.moisture_layers import (
    analyze_cavity_interface_moisture_enrichment,
    analyze_cavity_wall_moisture_layers,
)
from foundry_app.moisture_solver_3d import (
    MoistureGrid3DConfig,
    simulate_moisture_grid_3d,
)


def _result(cavity_mask: np.ndarray, *, shape: str, axis: str = "z"):
    nz, ny, nx = cavity_mask.shape
    sand_mask = ~cavity_mask
    density = 1000.0
    initial = 0.02
    liquid = np.zeros((2, nz, ny, nx), dtype=float)
    liquid[:, sand_mask] = density * initial

    # Mark all six-connected sand cells next to the cavity as enriched. The
    # next cell farther along each planar box normal stays below threshold.
    for k, j, i in np.argwhere(cavity_mask):
        for dk, dj, di in ((0, 0, -1), (0, 0, 1), (0, -1, 0),
                           (0, 1, 0), (-1, 0, 0), (1, 0, 0)):
            sk, sj, si = k + dk, j + dj, i + di
            if (0 <= sk < nz and 0 <= sj < ny and 0 <= si < nx
                    and sand_mask[sk, sj, si]):
                liquid[:, sk, sj, si] = density * 0.05

    config = SimpleNamespace(
        cavity_bounds_m=(1.0, float(nx - 1), 1.0, float(ny - 1), 1.0, float(nz - 1)),
        cavity_shape=shape,
        cavity_axis=axis,
        dry_bulk_density_kg_m3=density,
        initial_moisture_kg_per_kg_dry_sand=initial,
    )
    return SimpleNamespace(
        config=config,
        times_s=np.array([0.0, 1.0]),
        liquid_water_kg_m3=liquid,
        grid_shape=(nz, ny, nx),
        lengths_m=(float(nx), float(ny), float(nz)),
        sand_mask=sand_mask,
    )


def _interface_face_count(cavity: np.ndarray) -> int:
    sand = ~cavity
    return int(
        np.count_nonzero(cavity[:, :, 1:] & sand[:, :, :-1])
        + np.count_nonzero(cavity[:, :, :-1] & sand[:, :, 1:])
        + np.count_nonzero(cavity[:, 1:, :] & sand[:, :-1, :])
        + np.count_nonzero(cavity[:, :-1, :] & sand[:, 1:, :])
        + np.count_nonzero(cavity[1:, :, :] & sand[:-1, :, :])
        + np.count_nonzero(cavity[:-1, :, :] & sand[1:, :, :])
    )


class MoistureLayerDiagnosticTests(unittest.TestCase):
    def test_solver_builds_box_cylinder_and_sphere_cavities(self):
        cavity_counts = {}
        for shape, axis in (("box", "z"), ("cylinder", "x"),
                            ("cylinder", "y"), ("cylinder", "z"),
                            ("sphere", "z")):
            config = MoistureGrid3DConfig(
                length_x_m=0.08, length_y_m=0.08, length_z_m=0.08,
                cells_x=8, cells_y=8, cells_z=8,
                dry_bulk_density_kg_m3=1600.0,
                sand_cp_j_kgk=800.0,
                sand_k_w_mk=1.0,
                porosity=0.35,
                intrinsic_permeability_m2=0.0,
                initial_moisture_kg_per_kg_dry_sand=0.03,
                initial_temperature_c=20.0,
                ambient_temperature_c=20.0,
                ambient_relative_humidity=0.5,
                hot_face_contact_w_m2k=100.0,
                outside_heat_transfer_w_m2k=10.0,
                max_time_step_s=0.002,
                max_steps=1000,
                cavity_bounds_m=(0.02, 0.06, 0.02, 0.06, 0.02, 0.06),
                cavity_shape=shape,
                cavity_axis=axis,
                open_vapour_faces=(),
            )
            result = simulate_moisture_grid_3d([0.0, 0.002], [20.0, 20.0], config)
            cavity_cells = int((~result.sand_mask).sum())
            self.assertGreater(cavity_cells, 0, (shape, axis))
            self.assertLess(cavity_cells, result.sand_mask.size, (shape, axis))
            cavity_counts[(shape, axis)] = cavity_cells

        self.assertEqual(cavity_counts[("cylinder", "x")], cavity_counts[("cylinder", "y")])
        self.assertEqual(cavity_counts[("cylinder", "y")], cavity_counts[("cylinder", "z")])

    def test_box_wall_coverage_and_thickness_match_hand_count(self):
        cavity = np.zeros((8, 8, 8), dtype=bool)
        cavity[2:6, 2:6, 2:6] = True
        rows, metadata = analyze_cavity_interface_moisture_enrichment(
            _result(cavity, shape="box"), excess_water_kg_per_kg_dry=0.01
        )

        self.assertEqual(len(rows), 12)
        self.assertTrue(metadata["orientation_bins_are_physical_walls"])
        x_min = next(row for row in rows if row["time_s"] == 0 and row["wall"] == "x_min")
        self.assertEqual(x_min["columns_sampled"], 16)
        self.assertEqual(x_min["interface_area_m2"], 16.0)
        self.assertEqual(x_min["interface_area_coverage_fraction"], 1.0)
        self.assertEqual(x_min["mean_band_thickness_m_including_zero_columns"], 1.0)

    def test_curved_cavity_accounts_for_each_interface_face_once(self):
        nz = ny = nx = 9
        z, y, x = np.indices((nz, ny, nx))
        radius2 = (x - 4) ** 2 + (y - 4) ** 2
        cavity = (radius2 <= 2.5**2) & (z >= 2) & (z <= 6)
        rows, metadata = analyze_cavity_interface_moisture_enrichment(
            _result(cavity, shape="cylinder", axis="z"),
            excess_water_kg_per_kg_dry=0.01,
        )

        first_frame = [row for row in rows if row["time_s"] == 0]
        self.assertEqual(len(first_frame), 6)
        self.assertFalse(metadata["orientation_bins_are_physical_walls"])
        self.assertEqual(sum(row["columns_sampled"] for row in first_frame),
                         _interface_face_count(cavity))
        self.assertTrue(all(row["orientation_bin"] == row["wall"] for row in first_frame))
        limitation_text = " ".join(metadata["limitations"])
        self.assertIn("Cartesian", limitation_text)
        self.assertIn("oblique", limitation_text)
        self.assertTrue(all(row["interface_area_m2"] > 0 for row in first_frame))

    def test_legacy_function_alias_preserves_box_output(self):
        cavity = np.zeros((8, 8, 8), dtype=bool)
        cavity[2:6, 2:6, 2:6] = True
        result = _result(cavity, shape="box")
        current = analyze_cavity_interface_moisture_enrichment(
            result, excess_water_kg_per_kg_dry=0.01
        )
        legacy = analyze_cavity_wall_moisture_layers(
            result, excess_water_kg_per_kg_dry=0.01
        )
        self.assertEqual(current, legacy)

    def test_rejects_missing_cavity_and_invalid_threshold(self):
        cavity = np.zeros((6, 6, 6), dtype=bool)
        cavity[2:4, 2:4, 2:4] = True
        result = _result(cavity, shape="box")
        result.config.cavity_bounds_m = None
        with self.assertRaisesRegex(ValueError, "requires a cavity-mode"):
            analyze_cavity_interface_moisture_enrichment(
                result, excess_water_kg_per_kg_dry=0.01
            )
        result.config.cavity_bounds_m = (1, 5, 1, 5, 1, 5)
        with self.assertRaisesRegex(ValueError, "positive and finite"):
            analyze_cavity_interface_moisture_enrichment(
                result, excess_water_kg_per_kg_dry=float("nan")
            )


if __name__ == "__main__":
    unittest.main()
