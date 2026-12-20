"""Cell-centred finite volumes on a linear tetrahedral mesh.

Geometry and flux assembly are independently implemented. Coordinates are in
metres. Gmsh 2.2 ASCII physical surface tags identify boundary faces.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix, diags


@dataclass
class TetraFV:
    points: np.ndarray
    cells: np.ndarray
    boundary_tags: dict[tuple[int, int, int], int]

    def __post_init__(self):
        self.points = np.asarray(self.points, dtype=float)
        self.cells = np.asarray(self.cells, dtype=np.int64)
        p, c = self.points, self.cells
        if (p.ndim != 2 or p.shape[1] != 3 or c.ndim != 2 or c.shape[1] != 4
                or not len(c) or np.any(~np.isfinite(p)) or np.any(c < 0)
                or np.any(c >= len(p)) or any(len(set(row)) != 4 for row in c)):
            raise ValueError("Expected finite XYZ points and four distinct node indices per tetrahedron.")
        if len({tuple(sorted(row)) for row in c}) != len(c):
            raise ValueError("Duplicate tetrahedra are not supported.")
        xyz = p[c]
        self.centres = np.mean(xyz, axis=1)
        self.volumes = np.abs(np.linalg.det(xyz[:, 1:] - xyz[:, :1])) / 6
        if np.any(self.volumes <= 0) or np.any(~np.isfinite(self.volumes)):
            raise ValueError("Mesh contains a degenerate tetrahedron.")
        faces = {}
        for cell, nodes in enumerate(c):
            for opposite in range(4):
                key = tuple(sorted(np.delete(nodes, opposite)))
                faces.setdefault(key, []).append(cell)
        if any(len(owners) > 2 for owners in faces.values()):
            raise ValueError("Mesh contains a non-manifold face.")
        tags = {tuple(sorted(key)): int(value) for key, value in self.boundary_tags.items()}
        if any(key not in faces or len(faces[key]) != 1 for key in tags):
            raise ValueError("A tagged triangle is not an exterior tetrahedral face.")
        inner, outer = [], []
        for key, owners in faces.items():
            vertices = p[list(key)]
            centre = vertices.mean(axis=0)
            vector = np.cross(vertices[1] - vertices[0], vertices[2] - vertices[0]) / 2
            owner = owners[0]
            if np.dot(vector, centre - self.centres[owner]) < 0:
                vector = -vector
            area = np.linalg.norm(vector)
            if area <= 0:
                raise ValueError("Mesh contains a zero-area face.")
            normal = vector / area
            if len(owners) == 2:
                other = owners[1]
                distance = float(np.dot(self.centres[other] - self.centres[owner], normal))
                if distance <= 0:
                    raise ValueError("Adjacent tetrahedra overlap or have invalid face orientation.")
                inner.append((owner, other, area, normal, distance))
            else:
                distance = float(np.dot(centre - self.centres[owner], normal))
                outer.append((owner, area, normal, distance, tags.get(key, 0), centre))
        n = len(c)
        self.i = np.asarray([f[0] for f in inner], dtype=int)
        self.j = np.asarray([f[1] for f in inner], dtype=int)
        self.area = np.asarray([f[2] for f in inner])
        self.normal = np.asarray([f[3] for f in inner]).reshape(-1, 3)
        self.distance = np.asarray([f[4] for f in inner])
        self.boundary_i = np.asarray([f[0] for f in outer], dtype=int)
        self.boundary_area = np.asarray([f[1] for f in outer])
        self.boundary_normal = np.asarray([f[2] for f in outer]).reshape(-1, 3)
        self.boundary_distance = np.asarray([f[3] for f in outer])
        self.tags = np.asarray([f[4] for f in outer], dtype=int)
        self.boundary_centres = np.asarray([f[5] for f in outer]).reshape(-1, 3)
        d = self.centres[self.j] - self.centres[self.i]
        self.nonorthogonality_deg = np.degrees(np.arccos(np.clip(
            self.distance / np.maximum(np.linalg.norm(d, axis=1), 1e-300), -1, 1)))
        self.incidence = coo_matrix((np.r_[np.ones(len(inner)), -np.ones(len(inner))],
                                    (np.r_[self.i, self.j], np.tile(np.arange(len(inner)), 2))),
                                   shape=(n, len(inner))).tocsr()
        # Weighted least-squares cell gradients, with minimum-norm values where
        # the neighbour geometry has fewer than three independent directions.
        neighbours = [[] for _ in range(n)]
        for i, j in zip(self.i, self.j):
            neighbours[i].append(j)
            neighbours[j].append(i)
        rows, cols, values = [[], [], []], [[], [], []], [[], [], []]
        self.rank_deficient_cells = 0
        for cell, adjacent in enumerate(neighbours):
            if not adjacent:
                self.rank_deficient_cells += 1
                continue
            stencil = set(adjacent)
            frontier = set(adjacent)
            for _ in range(3):
                adjacent = np.asarray(sorted(stencil))
                if np.linalg.matrix_rank(self.centres[adjacent] - self.centres[cell]) == 3:
                    break
                next_frontier = {j for i in frontier for j in neighbours[i]} - stencil - {cell}
                if not next_frontier:
                    break
                stencil.update(next_frontier)
                frontier = next_frontier
            adjacent = np.asarray(sorted(stencil))
            delta = self.centres[adjacent] - self.centres[cell]
            if np.linalg.matrix_rank(delta) < 3:
                self.rank_deficient_cells += 1
            weight = 1 / np.maximum(np.linalg.norm(delta, axis=1), 1e-300)
            coefficients = np.linalg.pinv(delta * weight[:, None]) * weight[None, :]
            for axis in range(3):
                rows[axis].extend([cell] * (len(adjacent) + 1))
                cols[axis].extend([*adjacent, cell])
                values[axis].extend([*coefficients[axis], -coefficients[axis].sum()])
        cell_grad = [coo_matrix((values[a], (rows[a], cols[a])), shape=(n, n)).tocsr()
                     for a in range(3)]
        delta_matrix = -self.incidence.T
        average = coo_matrix((np.full(2 * len(inner), .5),
                              (np.tile(np.arange(len(inner)), 2), np.r_[self.i, self.j])),
                             shape=(len(inner), n)).tocsr()
        correction = self.normal - d / self.distance[:, None]
        self.normal_gradient = diags(1 / self.distance) @ delta_matrix
        for axis in range(3):
            self.normal_gradient = self.normal_gradient + diags(correction[:, axis]) @ average @ cell_grad[axis]
        self.normal_gradient = self.normal_gradient.tocsr()

    def quality(self):
        return {"cells": len(self.volumes), "volume_m3": float(self.volumes.sum()),
                "max_nonorthogonality_deg": float(np.max(self.nonorthogonality_deg, initial=0)),
                "rank_deficient_gradient_cells": self.rank_deficient_cells,
                "boundary_tags": sorted(set(self.tags.tolist()))}


def read_gmsh_tetra(path: str | Path, *, length_scale_m: float) -> TetraFV:
    """Read linear tetrahedra and tagged triangles from Gmsh 2.2 ASCII."""
    if not np.isfinite(length_scale_m) or length_scale_m <= 0:
        raise ValueError("Specify a positive conversion from mesh units to metres.")
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    def section(name):
        try:
            start = lines.index("$" + name)
            end = lines.index("$End" + name, start + 1)
            return lines[start + 1:end]
        except ValueError as exc:
            raise ValueError(f"Missing Gmsh {name} section.") from exc
    fmt = section("MeshFormat")
    if not fmt or fmt[0].split()[:2] != ["2.2", "0"]:
        raise ValueError("Export a Gmsh 2.2 ASCII mesh with linear tetrahedra.")
    nodes, elements = section("Nodes"), section("Elements")
    if int(nodes[0]) != len(nodes)-1 or int(elements[0]) != len(elements)-1:
        raise ValueError("Gmsh section count does not match its records.")
    index, points = {}, []
    for line in nodes[1:]:
        fields = line.split()
        if len(fields) != 4 or int(fields[0]) in index:
            raise ValueError("Invalid or duplicate Gmsh node.")
        index[int(fields[0])] = len(points)
        points.append([float(v) * length_scale_m for v in fields[1:]])
    cells, tags = [], {}
    for line in elements[1:]:
        fields = list(map(int, line.split()))
        _, kind, count = fields[:3]
        physical = fields[3] if count else 0
        nodes_in = fields[3+count:]
        if kind in (1, 15):
            continue
        if kind not in (2, 4) or len(nodes_in) != (3 if kind == 2 else 4):
            raise ValueError("Only linear triangles and tetrahedra are supported.")
        try:
            mapped = [index[node] for node in nodes_in]
        except KeyError as exc:
            raise ValueError("Element references an unknown node.") from exc
        if kind == 4:
            cells.append(mapped)
        else:
            key = tuple(sorted(mapped))
            if key in tags:
                raise ValueError("Duplicate boundary triangle.")
            tags[key] = physical
    return TetraFV(np.asarray(points), np.asarray(cells), tags)
