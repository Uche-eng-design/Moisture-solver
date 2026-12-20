"""Independent finite-volume liquid transport for coupled phase-change steps.

The mixed Richards equation uses van Genuchten retention and Mualem
conductivity. Internal face fluxes are shared by both adjacent cells.
"""
from __future__ import annotations

import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import coo_matrix

from .richards_flow_3d import _conductivity, _head_from_content


class RichardsTransport:
    """Advance liquid content on a closed set of connected control volumes.

    Geometry is in SI units. `normal_gradient`, when supplied, evaluates the
    face-normal derivative of a cell field on a nonorthogonal mesh.
    """

    def __init__(self, config, volumes, edge_i, edge_j, areas, distances,
                 elevation_difference, ksat, normal_gradient=None, jacobian_sparsity=None):
        config.validate()
        self.config = config
        self.volumes = np.asarray(volumes, dtype=float)
        self.i = np.asarray(edge_i, dtype=np.int64)
        self.j = np.asarray(edge_j, dtype=np.int64)
        self.area = np.asarray(areas, dtype=float)
        self.distance = np.asarray(distances, dtype=float)
        self.dz = np.asarray(elevation_difference, dtype=float)
        self.ksat = np.asarray(ksat, dtype=float)
        self.normal_gradient = normal_gradient
        n = self.volumes.size
        if (self.volumes.ndim != 1 or np.any(self.volumes <= 0)
                or not all(a.shape == self.i.shape for a in
                           (self.j, self.area, self.distance, self.dz, self.ksat))
                or np.any(self.area <= 0) or np.any(self.distance <= 0)
                or np.any(self.ksat < 0) or np.any(self.i < 0) or np.any(self.j < 0)
                or np.any(self.i >= n) or np.any(self.j >= n)
                or any(np.any(~np.isfinite(a)) for a in
                       (self.volumes, self.area, self.distance, self.dz, self.ksat))):
            raise ValueError("Invalid Richards control-volume geometry or conductivity.")
        rows = np.concatenate((np.arange(n), self.i, self.j))
        cols = np.concatenate((np.arange(n), self.j, self.i))
        self.sparsity = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n)).tocsc()
        if jacobian_sparsity is not None:
            self.sparsity = jacobian_sparsity.tocsc()
        elif normal_gradient is not None:
            self.sparsity = (self.sparsity @ self.sparsity).tocsc()

    def rhs(self, _time, theta):
        # Phase change can reduce content below the hydraulic residual value.
        # The retention law is evaluated at its limiting saturation there.
        evaluated = np.clip(theta, self.config.residual_water_content, self.config.porosity)
        head = _head_from_content(evaluated, self.config)
        relative_k = _conductivity(evaluated, np.ones_like(evaluated), self.config)
        ki, kj = relative_k[self.i] * self.ksat, relative_k[self.j] * self.ksat
        conductivity = 2 * ki * kj / np.maximum(ki + kj, 1e-300)
        if self.normal_gradient is None:
            gradient = (head[self.j] - head[self.i] + self.dz) / self.distance
        else:
            gradient = self.normal_gradient(head, self.dz)
        flow = -conductivity * self.area * gradient
        change = np.zeros_like(theta)
        np.add.at(change, self.i, -flow)
        np.add.at(change, self.j, flow)
        return change / self.volumes

    def advance(self, theta, dt):
        theta = np.asarray(theta, dtype=float)
        if (theta.shape != self.volumes.shape or np.any(~np.isfinite(theta))
                or np.any(theta < 0) or np.any(theta > self.config.porosity + 1e-9)
                or not np.isfinite(dt) or dt <= 0):
            raise ValueError("Liquid content must be finite, non-negative and within pore volume.")
        solution = solve_ivp(self.rhs, (0.0, dt), theta, method="BDF",
                             rtol=2e-7, atol=1e-10, jac_sparsity=self.sparsity,
                             max_step=min(dt, self.config.max_time_step_s))
        if not solution.success:
            raise ArithmeticError(f"Coupled Richards step failed: {solution.message}")
        result = solution.y[:, -1]
        if np.any(result < -1e-8) or np.any(result > self.config.porosity + 1e-8):
            raise ArithmeticError("Coupled Richards step exceeded physical pore-volume bounds.")
        result = np.clip(result, 0.0, self.config.porosity)
        error = float(np.dot(result - theta, self.volumes))
        if abs(error) > 1e-10 * max(float(np.dot(theta, self.volumes)), 1e-12):
            raise ArithmeticError("Coupled Richards step failed its water conservation check.")
        return result, len(solution.t) - 1
