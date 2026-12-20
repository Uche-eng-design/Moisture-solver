import csv
import tempfile
import unittest
from pathlib import Path

from cast_results import read_cast_sensor_history_with_locations, read_temperature_files


class CastSensorLocationJoinTests(unittest.TestCase):
    def _fixtures(self, root, sensor_id="S1"):
        history = root / "history.csv"
        with history.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("time_s", "sensor_id", "temperature_c"))
            writer.writerow((0, "S1", 25))
            writer.writerow((1, "S1", 120))
        locations = root / "locations.csv"
        with locations.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("Sensor ID", "X (mm)", "Y (mm)", "Z (mm)"))
            writer.writerow((sensor_id, 100, 200, 300))
        return history, locations

    def test_imported_location_file_joins_exact_ids_and_normalizes_mm(self):
        with tempfile.TemporaryDirectory() as temp:
            history, locations = self._fixtures(Path(temp))
            data = read_cast_sensor_history_with_locations(read_temperature_files([history]), locations)
        self.assertEqual(len(data.samples), 2)
        self.assertEqual({sample.entity_id for sample in data.samples}, {"S1"})
        self.assertTrue(all((sample.x_mm, sample.y_mm, sample.z_mm) == (100, 200, 300) for sample in data.samples))

    def test_unmatched_sensor_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            history, locations = self._fixtures(Path(temp), sensor_id="S2")
            with self.assertRaisesRegex(ValueError, "Could not match"):
                read_cast_sensor_history_with_locations(read_temperature_files([history]), locations)


if __name__ == "__main__":
    unittest.main()
