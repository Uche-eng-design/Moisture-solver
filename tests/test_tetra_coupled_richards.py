from itertools import permutations
import tempfile
from pathlib import Path
import unittest

import numpy as np

from foundry_app.moisture_solver_3d import MoistureGrid3DConfig, simulate_moisture_grid_3d
from foundry_app.richards_flow_3d import RichardsGrid3DConfig
from foundry_app.tetra_fv import TetraFV, read_gmsh_tetra
from foundry_app.tetra_moisture import RichardsMaterial, simulate_tetra_moisture
from foundry_app.field_comparison import compare_tetra_temperature


def cube_mesh(n=3):
    points = np.array([(x/n, y/n, z/n) for z in range(n+1)
                       for y in range(n+1) for x in range(n+1)])
    def node(v):
        x, y, z = v
        return int(x + (n+1) * (y + (n+1) * z))
    cells = []
    for z in range(n):
        for y in range(n):
            for x in range(n):
                for order in permutations(range(3)):
                    v = np.array([x, y, z])
                    vertices = [node(v)]
                    for axis in order:
                        v = v.copy()
                        v[axis] += 1
                        vertices.append(node(v))
                    cells.append(vertices)
    faces = {}
    for cell in cells:
        for omitted in range(4):
            key = tuple(sorted(cell[:omitted] + cell[omitted+1:]))
            faces[key] = faces.get(key, 0) + 1
    tags = {}
    for face, count in faces.items():
        if count == 1:
            x = points[list(face), 0]
            tags[face] = 1 if np.all(x == 0) else 2 if np.all(x == 1) else 3
    return TetraFV(points, np.array(cells), tags)


def material(**kwargs):
    values = dict(length_x_m=1, length_y_m=1, length_z_m=1, cells_x=3, cells_y=3, cells_z=3,
                  dry_bulk_density_kg_m3=1550, sand_cp_j_kgk=900, sand_k_w_mk=.5,
                  porosity=.38, intrinsic_permeability_m2=1e-12,
                  initial_moisture_kg_per_kg_dry_sand=.03, initial_temperature_c=25,
                  ambient_temperature_c=25, ambient_relative_humidity=.5,
                  hot_face_contact_w_m2k=100, outside_heat_transfer_w_m2k=10,
                  max_time_step_s=.05)
    values.update(kwargs)
    return MoistureGrid3DConfig(**values)


class TetraCouplingTests(unittest.TestCase):
    def test_geometry_and_constant_flux(self):
        mesh = cube_mesh()
        self.assertAlmostEqual(mesh.volumes.sum(), 1)
        self.assertEqual(set(mesh.tags), {1, 2, 3})
        np.testing.assert_allclose(mesh.normal_gradient @ np.ones(len(mesh.volumes)), 0, atol=1e-12)
        np.testing.assert_allclose(np.asarray(mesh.incidence.sum(axis=0)), 0)
        direction = np.array([2., -3., 4.])
        self.assertEqual(mesh.rank_deficient_cells, 0)
        np.testing.assert_allclose(mesh.normal_gradient @ (mesh.centres @ direction),
                                   mesh.normal @ direction, atol=1e-10)

    def test_heat_and_liquid_conservation(self):
        mesh = cube_mesh(2)
        result = simulate_tetra_moisture(mesh, [0, .05], [25, 100], material(), hot_tags={1},
                                        ambient_tags={2}, richards=RichardsMaterial(.38, .01, 2, 1.8, 1e-8))
        self.assertGreater(result.temperature_c[-1, mesh.centres[:, 0] < .3].mean(),
                           result.temperature_c[-1, mesh.centres[:, 0] > .7].mean())
        self.assertLess(abs(result.water_balance_error_kg), 1e-8)
        self.assertLess(abs(result.energy_balance_error_j), 1e-3)
        self.assertGreater(result.richards_internal_steps, 0)

    def test_structured_richards_is_in_phase_change_loop(self):
        config = material(length_x_m=.03, length_y_m=.03, length_z_m=.03)
        richards = RichardsGrid3DConfig(.03, .03, .03, 3, 3, 3, .38, .01, 2, 1.8,
                                        (1e-7, 1e-7, 1e-7), max_time_step_s=.05)
        result = simulate_moisture_grid_3d([0, .05], [25, 300], config, richards_config=richards)
        self.assertTrue(result.richards_coupled)
        self.assertGreater(result.richards_internal_steps, 0)
        self.assertLess(abs(result.water_balance_error_kg), 1e-10)

    def test_gmsh_reader_units(self):
        text = "$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n4\n1 0 0 0\n2 1000 0 0\n3 0 1000 0\n4 0 0 1000\n$EndNodes\n$Elements\n2\n1 2 2 7 7 1 2 3\n2 4 2 1 1 1 2 3 4\n$EndElements\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mesh.msh'
            path.write_text(text)
            mesh = read_gmsh_tetra(path, length_scale_m=.001)
        self.assertAlmostEqual(mesh.volumes[0], 1/6)
        self.assertIn(7, mesh.tags)

    def test_external_temperature_comparison(self):
        mesh = cube_mesh(2)
        result = simulate_tetra_moisture(mesh, [0, .05], [25, 25], material(), hot_tags={1})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'samples.csv'
            x, y, z = mesh.centres[0]
            path.write_text(f'time_s,x_m,y_m,z_m,temperature_c\n0,{x},{y},{z},25\n')
            metrics = compare_tetra_temperature(path, mesh, result, 1e-6)
            self.assertAlmostEqual(metrics['rmse_c'], 0)
            with self.assertRaisesRegex(ValueError, 'nearest cell'):
                path.write_text('time_s,x_m,y_m,z_m,temperature_c\n0,100,100,100,25\n')
                compare_tetra_temperature(path, mesh, result, 1e-6)


if __name__ == '__main__':
    unittest.main()
