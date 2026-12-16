"""Si's open-sided ankle boot. Dimensions use the exported metre scale."""

import numpy as np


def unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def edge_counts(f):
    edges = np.vstack([f[:, [i - 1, i]] for i in range(3)])
    _, first, count = np.unique(
        np.sort(edges), axis=0, return_index=True, return_counts=True
    )
    return edges[first[count == 1]]


def normals(v, f):
    a, b, c = v[f].transpose(1, 0, 2)
    n = np.cross(b - a, c - a)
    result = np.zeros_like(v)
    for indices in f.T:
        np.add.at(result, indices, n)
    return unit(result)


def si_lining(t, components):
    # Isolate the connected boot, excluding buckles, straps and rear pull loop.
    p = t.reshape(-1, 8)
    _, first, indices = np.unique(
        p[:, :3].round(5), axis=0, return_index=True, return_inverse=True
    )
    v = p[first, :3]
    f = indices.reshape(-1, 3)
    labels = components(len(v), np.vstack([f[:, :2], f[:, 1:]]))
    main = labels[f[:, 0]] == np.bincount(labels).argmax()

    # The sole meets the upper at a UV seam. Only the upper islands extend
    # above 50 mm. Keep the original open side slits and scalloped tongue.
    _, uv = np.unique(p[:, [0, 1, 2, 6, 7]], axis=0, return_inverse=True)
    tri = uv.reshape(-1, 3)
    island = components(len(p), np.vstack([tri[:, :2], tri[:, 1:]]))
    height = np.zeros(len(p))
    np.maximum.at(height, island[uv], p[:, 2])
    upper = f[main & (height[island[tri[:, 0]]] > 0.05)]
    edges = edge_counts(upper)
    low = v[edges, 2].max(axis=1) < 0.06
    sole, hem = edges[low], edges[~low]
    for loop in (hem, sole):
        if (
            len(loop) < 12
            or not np.array_equal(np.sort(loop[:, 0]), np.sort(loop[:, 1]))
            or len(np.unique(loop)) != len(loop)
        ):
            raise ValueError("Si: expected separate closed welt and collar contours")

    n = normals(v, upper)
    # On turned edges the source normals already face back into the boot.
    # Draw the lining inward toward the ankle there, preserving the slit.
    axis = np.array([np.sign(v[:, 0].mean()) * 0.079, 0.015])
    radial = np.c_[unit(v[:, :2] - axis), np.zeros(len(v))]
    mix = np.clip((v[:, 2:3] - 0.067) / 0.035, 0, 1)
    mix[hem] = 1
    # Project the offset toward each incident face normal. An averaged
    # normal alone pushes the lining through sharp folds at the vamp.
    a, b, c = v[upper].transpose(1, 0, 2)
    direction = unit(np.cross(b - a, c - a))
    offset = unit(n * (1 - mix) + radial * mix)
    for _ in range(45):
        for idx in upper.T:
            correction = np.maximum(0, 0.62 - (offset[idx] * direction).sum(1))
            np.add.at(offset, idx, 0.24 * direction * correction[:, None])
    inner = v - unit(offset) * np.interp(v[:, 2:3], [0.039, 0.060], [0.0026, 0.0012])
    # The lining meets the exterior at the two slit roots and two tongue folds.
    pinch = (
        (abs(v[:, 1] - 0.014) < 0.002)
        & (abs(v[:, 2] - 0.076) < 0.002)
        & (abs(v[:, 0] - axis[0]) > 0.0285)
    ) | ((abs(v[:, 1] + 0.030) < 0.002) & (abs(v[:, 2] - 0.112) < 0.002))
    pinch &= np.isin(np.arange(len(v)), hem)
    if pinch.sum() != 4:
        raise ValueError("Si: expected four binding junctions")
    inner[pinch] = v[pinch]
    inner[np.unique(sole), 2] += 0.002
    faces = []

    def vertices(xyz, normal, light, material):
        return np.column_stack(
            (xyz, normal, np.broadcast_to(light, len(v)), np.full(len(v), material))
        )

    def strip(loop, a, b):
        i, j = loop.T
        faces.extend([np.stack([a[j], a[i], b[i]], 1), np.stack([a[j], b[i], b[j]], 1)])

    # Roll a narrow leather binding over every open edge.
    wall_n = -normals(inner, upper)
    shade = np.clip((inner[:, 2] - 0.035) * 7 + 0.29, 0.24, 1)
    shade[np.unique(hem)] = 1
    wall = vertices(inner, wall_n, shade, 0)
    faces.append(wall[upper[:, ::-1]])
    i, j = hem.T
    tangent = np.zeros_like(v)
    for k in (i, j):
        np.add.at(tangent, k, unit(v[j] - v[i]))
    outward = unit(np.cross(tangent, v - inner))
    last = vertices(v, n, 0.68, 1)
    for fraction, light in [
        (0.2, 0.95),
        (0.58, 1),
        (0.85, 0.85),
        (1, 0.6),
    ]:
        r = v + (inner - v) * fraction
        layer = vertices(r, unit(outward + (1 - 2 * fraction) * radial), light, 1)
        strip(hem, last, layer)
        last = layer

    # Trace the full welt into a cupped insert. Retain toe spring and
    # the heel pitch instead of flattening the sole onto a single plane.
    center = np.array([axis[0], -0.035])

    def pitch(y):
        return np.interp(
            y,
            [-0.133, -0.08, -0.05, -0.036, 0.003, 0.023, 0.05],
            [0.024, 0.018, 0.019, 0.021, 0.038, 0.044, 0.047],
        )

    last = wall
    up = np.tile([0.0, 0.0, 1.0], (len(v), 1))
    for scale, rise, light in [
        (0.98, 0.005, 0.32),
        (0.967, 0.006, 0.52),
        (0.94, 0.006, 0.82),
        (0.91, 0.005, 0.68),
        (0.87, 0.005, 0.9),
        (0.78, 0.0045, 1),
        (0.65, 0.004, 1),
        (0.5, 0.004, 1),
        (0.35, 0.004, 1),
        (0.2, 0.004, 1),
        (0.1, 0.004, 1),
    ]:
        r = inner.copy()
        r[:, :2] = center + (inner[:, :2] - center) * scale
        r[:, 2] = pitch(r[:, 1]) + rise
        slope = (pitch(r[:, 1] + 0.005) - pitch(r[:, 1] - 0.005)) * 100
        normal = up.copy()
        normal[:, 1] = -slope
        layer = vertices(r, unit(normal), light, 2)
        strip(sole, layer, last)
        last = layer
    mid = np.array([*center, pitch(center[1]) + 0.004, 0.0, -0.35, 0.94, 1.0, 2.0])
    i, j = sole.T
    faces.append(np.stack([last[i], last[j], np.tile(mid, (len(i), 1))], 1))
    # Omit collapsed binding triangles where the seam closes.
    q = np.vstack(faces)
    return q[
        (
            np.linalg.norm(q[:, :, :3] - np.roll(q[:, :, :3], 1, axis=1), axis=2) > 1e-9
        ).all(1)
    ]
