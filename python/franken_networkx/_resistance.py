"""Electrical distances and weighted pair sums on a series network."""

from math import fsum, isfinite


class _ResistanceTree:
    def __init__(self, rows, parent, order):
        self.rows = rows
        self.parent = parent
        self.order = order

    @classmethod
    def from_matrix(cls, matrix, *, laplacian):
        """Recognize a positive tree after summing parallel conductances."""
        import numpy as np
        from scipy.sparse import triu

        n = matrix.shape[0]
        if n < 2 or matrix.nnz > 3 * n or matrix.dtype.kind not in "iuf":
            return None
        if (matrix != matrix.T).nnz or not np.isfinite(matrix.data).all():
            return None
        upper = triu(matrix, k=1, format="coo")
        upper.eliminate_zeros()
        if upper.nnz != n - 1:
            return None
        conductance = np.asarray(upper.data, dtype=float)
        if laplacian:
            conductance = -conductance
        lo, hi = float(conductance.min()), float(conductance.max())
        # Preserve the spectral fallback for nearly singular networks, whose
        # small modes may intentionally be discarded by the pseudoinverse.
        if lo <= 0 or lo / hi <= 1e-15 * n * n:
            return None
        diagonal = matrix.diagonal()
        if laplacian:
            # An overflow in integer degree sums can break the Laplacian
            # identity even if all represented branch conductances are positive.
            degree = np.bincount(upper.row, weights=conductance, minlength=n)
            degree += np.bincount(upper.col, weights=conductance, minlength=n)
            if not np.allclose(diagonal, degree, rtol=1e-12, atol=0):
                return None
        elif diagonal.min() < 0 or float(diagonal.max()) * (1e-15 * n * n) >= lo:
            return None
        rows = [[] for _ in range(n)]
        for a, b, c in zip(upper.row.tolist(), upper.col.tolist(), conductance.tolist()):
            r = 1.0 / c
            if not isfinite(r):
                return None
            rows[a].append((b, r))
            rows[b].append((a, r))

        # n-1 positive branches need not connect all vertices when the input
        # contains zero conductances. Verify connectivity before using the tree.
        parent = [None] * n
        parent[0] = (0, 0.0)
        order = [0]
        for u in order:
            for v, r in rows[u]:
                if parent[v] is None:
                    parent[v] = (u, r)
                    order.append(v)
        return cls(rows, parent, order) if len(order) == n else None

    def distances(self, source):
        """Series resistances add along the unique path from source."""
        distances = [0.0] * len(self.rows)
        walk = [(source, -1)]
        while walk:
            u, parent = walk.pop()
            for v, resistance in self.rows[u]:
                if v != parent:
                    distances[v] = distances[u] + resistance
                    walk.append((v, u))
        return distances

    def pair_sum(self, masses=None):
        """Sum over pairs, counting a branch once for each separated pair.

        Unit masses give the Kirchhoff index. For Kemeny's constant the
        masses are weighted degrees and each term is divided by total degree.
        """
        scale = 1 if masses is None else max(masses)
        mass = [1] * len(self.rows) if masses is None else [d / scale for d in masses]
        total = sum(mass) if masses is None else fsum(mass)
        terms = []
        for v in reversed(self.order[1:]):
            u, resistance = self.parent[v]
            other = total - mass[v]
            factor = other if masses is None else other / total
            terms.append(((resistance * scale) * mass[v]) * factor)
            mass[u] += mass[v]
        return fsum(terms)
