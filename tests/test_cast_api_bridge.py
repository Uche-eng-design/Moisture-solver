import tempfile
import unittest
from pathlib import Path

from foundry_app.cast_api_bridge import (
    write_hyperview_2024_tcl_temperature_export_script,
    write_hyperview_temperature_export_script,
)


class HyperView2024TclExporterTests(unittest.TestCase):
    def test_script_targets_all_temperature_frames_and_records_inventory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_hyperview_2024_tcl_temperature_export_script(
                Path(temp_dir) / "export_cast.tcl")
            text = path.read_text(encoding="utf-8")

        self.assertEqual(path.suffix, ".tcl")
        self.assertIn("subcase GetSimulationList", text)
        self.assertIn('query SetQuery "node.id node.pool node.coords component.id component.pool component.name result.value"', text)
        self.assertIn("node_pool_raw", text)
        self.assertIn("GetDataComponentList $subcase_id $datatype", text)
        self.assertIn("hyperview_cast_temperature_raw.csv", text)
        self.assertIn("hyperview_cast_result_inventory.txt", text)
        self.assertIn("coverage count changed", text)
        self.assertIn('set requested_data_type "Mold Temperature"', text)
        self.assertIn("GetDataTypeBinding $temperature_type", text)
        self.assertIn("GetSubcaseLabel $subcase_id", text)

    def test_tcl_exporter_can_request_cast_temperature_result(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_hyperview_2024_tcl_temperature_export_script(
                Path(temp_dir) / "export_cast.tcl", data_type="Temperature")
            text = path.read_text(encoding="utf-8")
        self.assertIn('set requested_data_type "Temperature"', text)

    def test_tcl_exporter_rejects_nonthermal_result_type(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ValueError):
                write_hyperview_2024_tcl_temperature_export_script(
                    Path(temp_dir) / "export_cast.tcl", data_type="Pressure")

    def test_2025_exporter_accepts_mold_temperature(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_hyperview_temperature_export_script(
                "model.h3d", "result.h3d", Path(temp_dir) / "export.py",
                data_type="Mold Temperature")
            text = path.read_text(encoding="utf-8")
        self.assertIn('"data_type": "Mold Temperature"', text)
        self.assertIn('"Mold Temperature"', text)


if __name__ == "__main__":
    unittest.main()
