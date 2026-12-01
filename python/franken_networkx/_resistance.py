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

        return cls._from_rows(rows)

    @classmethod
    def from_unweighted_edges(cls, nodes, edges):
        """Recognize a simple unit tree without requiring a sparse matrix."""
        index = {node: i for i, node in enumerate(nodes)}
        rows = [[] for _ in nodes]
        edge_count = 0
        for u, v in edges:
            a, b = index[u], index[v]
            if a != b:
                rows[a].append((b, 1.0))
                rows[b].append((a, 1.0))
                edge_count += 1
        if len(nodes) < 2 or edge_count != len(nodes) - 1:
            return None
        return cls._from_rows(rows)

    @classmethod
    def _from_rows(cls, rows):
        # n-1 positive branches need not connect all vertices when the input
        # contains zero conductances. Verify connectivity before using the tree.
        n = len(rows)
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

    def distance_sums(self):
        """Sum resistance distances from every vertex in linear time.

        The downward pass counts each branch once per descendant. The upward
        pass sends the contribution of the other branches across each edge.
        Prefix/suffix sums avoid subtracting a large child contribution from a
        nearly equal total, which loses accuracy on unbalanced weighted trees.
        """
        n = len(self.rows)
        size = [1] * n
        below = [0.0] * n
        for v in reversed(self.order[1:]):
            size[self.parent[v][0]] += size[v]
        try:
            for u in reversed(self.order):
                below[u] = fsum(
                    below[v] + resistance * size[v]
                    for v, resistance in self.rows[u]
                    if v != self.parent[u][0]
                )
            above = [0.0] * n
            result = [0.0] * n
            for u in self.order:
                result[u] = fsum((below[u], above[u]))
                children = [
                    (v, resistance) for v, resistance in self.rows[u]
                    if v != self.parent[u][0]
                ]
                terms = [
                    below[v] + resistance * size[v]
                    for v, resistance in children
                ]
                suffix = [0.0] * (len(terms) + 1)
                for i in range(len(terms) - 1, -1, -1):
                    suffix[i] = suffix[i + 1] + terms[i]
                prefix = 0.0
                for i, (v, resistance) in enumerate(children):
                    above[v] = fsum((
                        above[u], prefix, suffix[i + 1],
                        resistance * (n - size[v]),
                    ))
                    prefix += terms[i]
        except OverflowError:
            return None
        # Keep the numerical solver's behavior for unrepresentable distances.
        return result if all(isfinite(value) and value > 0 for value in result) else None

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


class _GroundedResistance:
    """One sparse factorization shared by all terminal and trace queries."""

    def __init__(self, factor, keep, scale):
        self.factor = factor
        self.keep = keep
        self.scale = scale

    @classmethod
    def from_laplacian(cls, laplacian, ground=None, *, single_pair=False):
        import numpy as np
        from scipy.sparse.csgraph import connected_components
        from scipy.sparse.linalg import splu

        n = laplacian.shape[0]
        if n < 2 or laplacian.dtype.kind not in "iuf":
            return None
        if not single_pair and (n < 128 or laplacian.nnz > 16 * n):
            return None
        matrix = laplacian.astype(float).tocsr()
        matrix.eliminate_zeros()
        if not np.isfinite(matrix.data).all() or (matrix != matrix.T).nnz:
            return None
        diagonal = matrix.diagonal()
        scale = float(diagonal.max())
        if scale <= 0 or diagonal.min() <= 0:
            return None
        matrix.data /= scale
        offdiag = matrix.copy()
        offdiag.setdiag(0)
        offdiag.eliminate_zeros()
        # A positive connected network admits a grounded inverse. Retain the
        # spectral convention for signed or nearly disconnected networks:
        # lambda_2 >= 4*c_min/(n*(n-1)) and lambda_max <= 2*max_degree.
        if not offdiag.nnz or offdiag.data.max() > 0:
            return None
        weighted_degree = np.asarray(-offdiag.sum(axis=1)).ravel()
        if not np.allclose(weighted_degree, matrix.diagonal(), rtol=1e-12, atol=0):
            return None
        # It suffices for the branches above the threshold to connect all
        # nodes. A tiny redundant branch cannot reduce a positive network's
        # spectral gap. Keep it in the matrix supplied to the solver.
        weak = -offdiag.data <= 1e-15 * n * n
        if weak.any():
            offdiag.data[weak] = 0
            offdiag.eliminate_zeros()
        if connected_components(offdiag, directed=False, return_labels=False) != 1:
            return None
        if ground is None:
            ground = int(diagonal.argmax())
        keep = np.flatnonzero(np.arange(n) != ground)
        try:
            factor = splu(matrix[keep][:, keep].tocsc())
        except RuntimeError:
            return None
        return cls(factor, keep, scale)

    def inverse_columns(self):
        """Solve for consecutive columns without allocating a dense identity."""
        import numpy as np

        size = len(self.keep)
        for start in range(0, size, 32):
            end = min(start + 32, size)
            indices = np.arange(start, end)
            rhs = np.zeros((size, end - start), order="F")
            rhs[indices, np.arange(end - start)] = 1
            yield indices, self.factor.solve(rhs)

    def inverse_diagonal(self):
        import numpy as np

        diagonal = np.zeros(len(self.keep) + 1)
        for indices, columns in self.inverse_columns():
            diagonal[self.keep[indices]] = columns[indices, np.arange(len(indices))]
        return diagonal

    def distances_from_ground(self):
        # With the queried terminal grounded, R(i, ground) = inverse[i,i].
        return self.inverse_diagonal() / self.scale

    def all_distances(self, nodes):
        import numpy as np

        # Store the inverse columns directly in the mandatory result dicts,
        # then finish R(i,j) = Qii + Qjj - 2*Qij once the diagonal is known.
        n = len(nodes)
        kept_nodes = [nodes[i] for i in self.keep]
        diagonal = np.zeros(n)
        result = {node: dict.fromkeys(nodes, 0.0) for node in nodes}
        for indices, columns in self.inverse_columns():
            diagonal[self.keep[indices]] = columns[indices, np.arange(len(indices))]
            for i, column in zip(self.keep[indices], columns.T):
                result[nodes[i]].update(zip(kept_nodes, column.tolist()))
        for i, row in enumerate(result.values()):
            for j, (node, value) in enumerate(row.items()):
                row[node] = float((diagonal[i] + diagonal[j] - 2 * value) / self.scale)
        return result

    def pair_sum(self, masses=None):
        """Sum weighted unordered pair resistances using the grounded inverse."""
        import numpy as np

        diagonal = self.inverse_diagonal()[self.keep]
        if masses is None:
            weights = np.ones(len(self.keep))
            total = len(self.keep) + 1
            multiplier = total / self.scale
        else:
            # Kemeny's constant = sum_{i<j} d_i*d_j*R(i,j) / sum(d).
            # Scale degrees before the two solves to keep the sum finite.
            largest = float(np.max(masses))
            scaled = np.asarray(masses, dtype=float) / largest
            weights = scaled[self.keep]
            total = scaled.sum()
            multiplier = largest / self.scale
        mean = self.factor.solve(weights / total)
        return float((weights @ (diagonal - mean)) * multiplier)
