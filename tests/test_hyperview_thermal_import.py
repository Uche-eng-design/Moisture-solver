import tempfile
import unittest
from pathlib import Path

from cast_results import read_hyperview_temperature_export
from foundry_app.hyperview_mapping import map_hyperview_nodes_to_hot_face


class HyperViewThermalImportTests(unittest.TestCase):
    HEADER = (
        "result_type,subcase_id,subcase_label_raw,simulation_id,simulation_label_raw,"
        "node_id,contour_value_raw,x_raw,y_raw,z_raw,node_pool_raw,component_id_raw,"
        "component_pool_raw,component_name_raw\n"
    )

    def _write(self, result_types):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name) / "thermal.csv"
        rows = []
        for frame, temp_type in enumerate(result_types):
            rows.append(
                f"{temp_type},1,Filling,{frame},{frame},100,{523.15},"
                f"0.01,0.02,0.03,1,7,1,Mould\n"
            )
        path.write_text(self.HEADER + "".join(rows), encoding="utf-8")
        return path

    def test_imports_mold_temperature_and_normalizes_units(self):
        path = self._write(["Mold Temperature", "Mold Temperature"])
        data = read_hyperview_temperature_export(
            path, temperature_unit="K", coordinate_unit="m", time_unit="s", subcase_id="1")
        self.assertEqual(len(data.samples), 2)
        self.assertAlmostEqual(data.samples[0].temperature_c, 250.0)
        self.assertAlmostEqual(data.samples[0].x_mm, 10.0)
        self.assertAlmostEqual(data.samples[1].time_s, 1.0)

    def test_rejects_mixed_temperature_result_types(self):
        path = self._write(["Temperature", "Mold Temperature"])
        with self.assertRaisesRegex(ValueError, "mixed|tagged only|requires rows"):
            read_hyperview_temperature_export(
                path, temperature_unit="K", coordinate_unit="m", time_unit="s", subcase_id="1")

    def test_preserves_repeated_node_ids_across_node_pools(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name) / "thermal.csv"
        path.write_text(
            self.HEADER
            + "Mold Temperature,1,Filling,0,0,100,523.15,0.01,0.02,0.03,1,7,1,Mould\n"
            + "Mold Temperature,1,Filling,0,0,100,523.15,0.04,0.05,0.06,2,7,1,Mould\n"
            + "Mold Temperature,1,Filling,1,1,100,513.15,0.01,0.02,0.03,1,7,1,Mould\n"
            + "Mold Temperature,1,Filling,1,1,100,513.15,0.04,0.05,0.06,2,7,1,Mould\n",
            encoding="utf-8",
        )
        data = read_hyperview_temperature_export(
            path, temperature_unit="K", coordinate_unit="m", time_unit="s", subcase_id="1")
        self.assertEqual(len(data.samples), 4)
        self.assertEqual(len({sample.entity_id for sample in data.samples}), 2)

    def test_mold_temperature_can_map_to_hot_face(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name) / "thermal.csv"
        with path.open("w", newline="", encoding="utf-8") as stream:
            import csv
            writer = csv.writer(stream)
            writer.writerow(self.HEADER.strip().split(","))
            for time_s in range(2):
                for i, y_m in enumerate((0.0, 0.01, 0.02)):
                    for j, z_m in enumerate((0.0, 0.01, 0.02)):
                        writer.writerow((
                            "Mold Temperature", 1, "Filling", time_s, time_s,
                            i * 3 + j + 1, 500 + time_s, 0, y_m, z_m, 1, 7, 1, "Mould",
                        ))
        mapped = map_hyperview_nodes_to_hot_face(
            path, target_cells_y=2, target_cells_z=2,
            target_length_y_m=0.02, target_length_z_m=0.02,
            coordinate_axis_normal="x", plane_position=0, plane_tolerance=1e-9,
            coordinate_unit="m", time_unit="s", temperature_unit="C",
            subcase_id="1", source_part_identity=("7", "1", "Mould"),
        )
        self.assertEqual(mapped.times_s, (0.0, 1.0))
        self.assertEqual(mapped.source_node_count, 9)


if __name__ == "__main__":
    unittest.main()

