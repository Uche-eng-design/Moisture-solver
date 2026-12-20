"""Sparse, positivity-preserving backward-Euler finite-volume kernels."""

from __future__ import annotations

import math

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import cg


def solve_backward_euler_diffusion(
    old_values,
    storage_coefficients,
    edge_i,
    edge_j,
    edge_conductance,
    boundary_i,
    boundary_conductance,
    boundary_value,
    dt: float,
    *,
    relative_tolerance: float = 1e-10,
    max_iterations: int | None = None,
):
    """Solve `storage*du/dt = div(G grad(u))` on a finite-volume graph.

    Conductances are already integrated over their face area. Internal edge
    fluxes are equal-and-opposite. Boundary terms are Robin/Dirichlet-like
    conductances to prescribed reservoir values. The resulting M-matrix
    preserves non-negative states for non-negative data, up to solver error.
    """
    old = np.asarray(old_values, dtype=float)
    storage = np.asarray(storage_coefficients, dtype=float)
    ei = np.asarray(edge_i, dtype=np.int64)
    ej = np.asarray(edge_j, dtype=np.int64)
    eg = np.asarray(edge_conductance, dtype=float)
    bi = np.asarray(boundary_i, dtype=np.int64)
    bg = np.asarray(boundary_conductance, dtype=float)
    bv = np.asarray(boundary_value, dtype=float)
    n = old.size
    if (old.ndim != 1 or storage.shape != old.shape or np.any(~np.isfinite(old))
            or np.any(~np.isfinite(storage)) or np.any(storage <= 0)):
        raise ValueError("Implicit diffusion values and storage must be finite 1D arrays with positive storage.")
    if not math.isfinite(dt) or dt <= 0 or not math.isfinite(relative_tolerance) or relative_tolerance <= 0:
        raise ValueError("Implicit diffusion timestep and tolerance must be finite and positive.")
    if ei.shape != ej.shape or ei.shape != eg.shape or np.any(~np.isfinite(eg)) or np.any(eg < 0):
        raise ValueError("Internal face indices and non-negative conductances must have matching lengths.")
    if bi.shape != bg.shape or bi.shape != bv.shape or np.any(~np.isfinite(bg)) or np.any(bg < 0) or np.any(~np.isfinite(bv)):
        raise ValueError("Boundary indices, conductances and values must have matching finite arrays.")
    if (np.any(ei < 0) or np.any(ei >= n) or np.any(ej < 0) or np.any(ej >= n)
            or np.any(bi < 0) or np.any(bi >= n)):
        raise ValueError("Implicit diffusion face index falls outside the active-cell vector.")

    storage_rate = storage / dt
    diagonal = storage_rate.copy()
    np.add.at(diagonal, ei, eg)
    np.add.at(diagonal, ej, eg)
    np.add.at(diagonal, bi, bg)
    rhs = storage_rate * old
    np.add.at(rhs, bi, bg * bv)
    rows = np.concatenate((np.arange(n), ei, ej, ei, ej, bi))
    cols = np.concatenate((np.arange(n), ei, ej, ej, ei, bi))
    data = np.concatenate((storage_rate, eg, eg, -eg, -eg, bg))
    matrix = coo_matrix((data, (rows, cols)), shape=(n, n)).tocsr()
    preconditioner = coo_matrix((1.0 / diagonal, (np.arange(n), np.arange(n))), shape=(n, n)).tocsr()
    maxiter = max_iterations or max(100, min(5000, 4 * n))
    try:
        result, info = cg(matrix, rhs, M=preconditioner, rtol=relative_tolerance,
                          atol=0.0, maxiter=maxiter)
    except TypeError as exc:
        # SciPy <= 1.11 calls the relative tolerance `tol`; preserve support
        # for bundled solver Python environments as well as current SciPy.
        if "rtol" not in str(exc):
            raise
        result, info = cg(matrix, rhs, M=preconditioner,
                          tol=relative_tolerance, atol=0.0, maxiter=maxiter)
    if info != 0:
        residual = float(np.linalg.norm(matrix @ result - rhs) / max(np.linalg.norm(rhs), 1e-30))
        raise ArithmeticError(f"Implicit finite-volume solve did not converge (CG info={info}, relative residual={residual:.3g}).")
    if np.any(~np.isfinite(result)):
        raise ArithmeticError("Implicit finite-volume solve produced a non-finite state.")
    return result
