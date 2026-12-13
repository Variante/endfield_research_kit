"""Conditional hand contact for seated modular previews, in upright OBJ space."""
import math
from pathlib import Path


def _surface(path, groups, *, hands):
    positions, weights, triangles = [], [], []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("v "):
                x, y, z = map(float, line.split()[1:4])
                positions.append((x, z, -y))
            elif line.startswith("#@skin "):
                row = line.split()[1:]
                weights.append([(groups[int(b)], round(255 * float(w)))
                                for b, w in zip(row[:4], row[4:8]) if float(w) > 0])
            elif not hands and line.startswith("f "):
                face = tuple(int(k.split("/")[0])-1 for k in line.split()[1:])
                if len(face) == 3:
                    triangles.append(face)
    if len(positions) != len(weights):
        return {}, []
    points = {}
    for i, (p, influences) in enumerate(zip(positions, weights)):
        primary = max(influences, key=lambda pair: pair[1], default=(0, 0))[0]
        if not (5 <= primary <= 36 if hands else primary in (37, 40)):
            continue
        # Match the viewer's byte weights and residual body influence.
        active = [(g, w) for g, w in influences if g and w]
        total = sum(w for _, w in active)
        if total < 255:
            active.append((0, 255-total))
        points[i] = (p, [(g, w / max(255, total)) for g, w in active],
                     int(primary == 6 or primary >= 22))
    return points, [t for t in triangles if all(i in points for i in t)]


def _pose(point, frame):
    (x, y, z), weights, _ = point
    out = [0., 0., 0.]
    for group, weight in weights:
        start = (group - 1 if group else 42) * 16
        for i in range(3):
            j = start + i
            out[i] += weight * (x*frame[j] + y*frame[j+4] + z*frame[j+8] + frame[j+12])
    return out


def _gaps(hands, thighs, triangles, frame):
    # Index only cells occupied by the hands. Cast vertical rays against
    # the actual trouser surface, independently for the two wrists.
    cells = {}
    for p in hands.values():
        x, y, z = _pose(p, frame)
        cells.setdefault((math.floor(x*40), math.floor(z*40)), []).append((x, y, z, p[2]))
    points = {i: _pose(p, frame) for i, p in thighs.items()}
    gap = [math.inf, math.inf]
    for i, j, k in triangles:
        a, b, c = points[i], points[j], points[k]
        x, y, z = a
        u, v, w = b[0]-x, b[1]-y, b[2]-z
        r, s, t = c[0]-x, c[1]-y, c[2]-z
        det = u*t - r*w
        if abs(det) < 1e-10:
            continue
        for ix in range(math.floor(min(x,b[0],c[0])*40), math.floor(max(x,b[0],c[0])*40)+1):
            for iz in range(math.floor(min(z,b[2],c[2])*40), math.floor(max(z,b[2],c[2])*40)+1):
                for px, py, pz, side in cells.get((ix, iz), ()):
                    f = ((px-x)*t - (pz-z)*r) / det
                    g = ((pz-z)*u - (px-x)*w) / det
                    if f >= 0 and g >= 0 and f+g <= 1:
                        gap[side] = min(gap[side], py - (y + f*v + g*s))
    return gap


def _rest_offset(samples):
    # Only a nearly stationary hand already just above the lap is a
    # contact candidate. Leave raised hands and gestures alone.
    if not samples or max(samples) > .06 or max(samples)-min(samples) > .02:
        return 0.
    return round(max(0., min(samples) - .003), 6)


def lap_offsets(mesh_dir, meshes, parts, draws, frames):
    bands = {}
    for idx, _, _, lod, *_ in draws:
        name = Path(meshes[idx]["rel"]).name.lower()
        if idx in parts and ("_body_" in name or "_cloth_" in name):
            bands.setdefault(lod, set()).add(idx)
    offsets = []
    for indices in bands.values():
        if len(indices) != 2:
            return (0., 0.)
        body, cloth = sorted(indices, key=lambda i: "_body_" not in meshes[i]["rel"].lower())
        if not any(7 <= g <= 36 for g in parts[body]):
            continue
        hands, _ = _surface(mesh_dir / Path(meshes[body]["rel"]).name, parts[body], hands=True)
        thighs, triangles = _surface(mesh_dir / Path(meshes[cloth]["rel"]).name, parts[cloth], hands=False)
        # A single displacement for the entire loop and every displayed
        # LOD avoids pumping at frame boundaries and jumps at LOD switches.
        probes = [frames[round((len(frames)-1)*i/12)] for i in range(13)]
        samples = [_gaps(hands, thighs, triangles, f) for f in probes]
        offsets.append(tuple(_rest_offset(side) for side in zip(*samples)))
    return tuple(map(min, zip(*offsets))) if offsets else (0., 0.)
