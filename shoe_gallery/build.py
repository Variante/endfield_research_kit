"""Build local shoe pairs from AnimeStudio LOD0 triangle OBJs."""

import itertools
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "export_full/game"
OUT = Path(__file__).parent / "data"
# cloth mesh, atlas, highest component accepted (cm), opening height (cm).
# Negative openings cut a continuous leg or a sealed mesh at this plane.
RECIPES = {
    "endminm": (2, 2, 20, 16),
    "endminf": (1, 1, 16, 12),
    "pelica": (2, 2, 24, -19),
    "chen": (1, 1, 51, 49),
    "wolfgd": (2, 2, 19, -17.6),
    "ikut": (1, 1, 15, 12),
    "azrila": (1, 1, 68, -19),
    "seraph": (1, 1, 18, -11),
    "avywen": (1, 1, 20, 18),
    "aglina": (1, 1, 19, 13),
    "aurora": (1, 1, 20, 14),
    "lifeng": (1, 1, 20, 12),
    "laevat": (2, 2, 38, 31),
    "yvonne": (1, 1, 28, -22),
    "karin": (1, 1, 28, -24),
    "meurs": (1, 1, 21, -16),
    "whiten": (1, 1, 28, -24),
    "bounda": (1, 1, 28, -24),
    "antal": (1, 1, 21, -16),
    "deepfin": (1, 1, 22, 17),
    "ardelia": (2, 2, 24, 22),
    "lastrite": (1, 1, 20, -18),
    "tangtang": (2, 2, 16, 9),
    "wulfa": (2, 2, 34, 31),
    "pograni": (3, 2, 30, -23),
    "zhuangfy": (1, 1, 46, 45),
    "mifu": (1, 1, 28, -25),
    "lizhiyan": (2, 2, 22, 17),
    "camille": (3, 2, 16, 15),
    "typhoea": (1, 1, 33, -30),
    "liino": (1, 1, 19, -13),
    "jsspsi": (1, 1, 19, 14),
    "minghe": (2, 2, 15, 10),
    "mimino": (1, 1, 32, -26),
    "sweetpie": (1, 1, 37, 14),
}
EXTRAS = {
    "lastrite": [(4, 1)],
    "tangtang": [(1, 1)],
    "typhoea": [(2, 2)],
    "liino": [(3, 1), (6, 1)],
}


def components(size, edges):
    return connected_components(
        coo_matrix((np.ones(len(edges)), edges.T), shape=(size, size)), directed=False
    )[1]


def read_mesh(p):
    lines = p.read_text().splitlines()

    def values(key):
        return np.array(
            [x.split()[1:] for x in lines if x.startswith(key + " ")], float
        )

    v, n, u = map(values, ("v", "vn", "vt"))
    faces = np.array(
        [[i.split("/") for i in x.split()[1:]] for x in lines if x.startswith("f ")],
        int,
    )
    if faces.shape[1:] != (3, 3) or not (faces == faces[:, :, :1]).all():
        raise ValueError(f"Expected unified triangle indices in {p}")
    f = faces[:, :, 0] - 1
    _, i = np.unique(v.round(5), axis=0, return_inverse=True)
    labels = components(i.max() + 1, np.vstack([i[f[:, :2]], i[f[:, 1:]]]))[i]
    return {"v": v, "n": n, "uv": u, "l": labels, "f": f, "path": str(p.name)}


def clip(t, h):
    # Clip triangles in attribute space so UV seams survive.
    inside = t[:, :, 2] < h
    result = list(t[inside.all(1)])
    for tri in t[inside.any(1) & ~inside.all(1)]:
        poly = []
        for i, b in enumerate(tri):
            a = tri[i - 1]
            if (a[2] < h) != (b[2] < h):
                poly.append(a + (b - a) * ((h - a[2]) / (b[2] - a[2])))
            if b[2] < h:
                poly.append(b)
        for j in range(2, len(poly)):
            result.append([poly[0], poly[j - 1], poly[j]])
    return np.array(result)


def lining(t, h):
    # Weld UV splits for edge detection only. Trace the collar closest to the fit height.
    v, i = np.unique(t[:, :, :3].reshape(-1, 3).round(5), axis=0, return_inverse=True)
    f = i.reshape(-1, 3)
    edges, count = np.unique(
        np.sort(np.vstack([f[:, [k - 1, k]] for k in range(3)])),
        axis=0,
        return_counts=True,
    )
    e = edges[count == 1]
    labels = components(len(v), e)
    candidates = []
    for k in np.unique(labels[e]):
        seg = e[labels[e[:, 0]] == k]
        q = v[np.unique(seg)]
        if len(q) < 6 or min(np.ptp(q, 0)[:2]) < 0.026:
            continue
        candidates.append((abs(q[:, 2].mean() - h), seg, q))
    if not candidates:
        return None
    error, seg, q = min(candidates, key=lambda x: x[0])
    if error > 0.045 and h > 0.12:
        return None
    center = (q.max(0) + q.min(0)) / 2
    a = v[seg]
    # Roll the edge inward, darken down the shaft, close with a recessed footbed.
    lip = q[:, 2].min()
    base = min(lip - 0.014, 0.065 if np.ptp(v[:, 1]) < 0.235 else 0.046)
    rings = []

    def ring(r, shade):
        rings.append(np.concatenate([r, np.full((*r.shape[:2], 1), shade)], 2))

    for scale, drop, shade in [
        (1, 0, 0.62),
        (0.95, 0.002, 0.95),
        (0.87, -0.001, 0.68),
        (0.81, -0.006, 0.4),
    ]:
        r = a.copy()
        r[:, :, :2] = center[:2] + (a[:, :, :2] - center[:2]) * scale
        r[:, :, 2] += drop
        ring(r, shade)

    # Intersect the shaft with horizontal planes. Sparse rings on the
    # calf can be several centimetres apart, so interpolate along edges.
    midpoint = center[:2]
    delta = a[:, :, :2] - midpoint
    width = np.ptp(q, 0)[:2]
    ends = v[edges]
    for z in np.arange(lip - 0.018, 0.10, -0.015):
        hits = ends[(ends[:, 0, 2] < z) != (ends[:, 1, 2] < z)]
        start, step = hits[:, 0], hits[:, 1] - hits[:, 0]
        points = start + step * ((z - start[:, 2]) / step[:, 2])[:, None]
        near = points[np.linalg.norm(points[:, :2] - midpoint, axis=1) < 0.068, :2]
        if len(near) > 5:
            midpoint = (near.min(0) + near.max(0)) * 0.5
            width = np.minimum(0.038, 0.55 * np.ptp(near, 0))
        r[:, :, :2] = midpoint + delta * np.minimum(0.67, width / np.ptp(q, 0)[:2])
        r[:, :, 2] = z
        ring(r, 0.24)

    for scale, dz, shade in [
        (0.64, 0.006, 0.16),
        (0.61, 0.001, 0.34),
        (0.54, 0.002, 0.51),
        (0, 0.001, 0.60),
    ]:
        r[:, :, :2] = midpoint + delta * np.minimum(
            scale, np.minimum(width, 0.043) / np.ptp(q, 0)[:2]
        )
        r[:, :, 2] = base + dz
        ring(r, shade)
    faces = []
    for p, b in itertools.pairwise(rings):
        faces.append(np.stack([p[:, 0], p[:, 1], b[:, 0]], 1))
        if b is not rings[-1]:
            faces.append(np.stack([b[:, 0], p[:, 1], b[:, 1]], 1))
    return np.vstack(faces)


def split(mesh, side, limit, opening, continuous):
    v, n, u, l, f = [mesh[k] for k in ("v", "n", "uv", "l", "f")]
    low, high = np.full(l.max() + 1, np.inf), np.full(l.max() + 1, -np.inf)
    np.minimum.at(low, l, v[:, 2])
    np.maximum.at(high, l, v[:, 2])
    main = -1
    if continuous:
        main = np.bincount(l[(v[:, 0] * side > 0) & (v[:, 2] < 0.06)]).argmax()
    keep = (high < limit / 100) & (low < limit / 100 - 0.005)
    if continuous:
        keep[main] = True
    if "wolfgd" in mesh["path"].lower():
        # Retain the ankle backing under the three straps.
        keep |= (low < 0.06) & (high > 0.8)
    if "sweetpie" in mesh["path"].lower():
        # The sock shares a welded edge with the upper but has its own UV island.
        island = components(len(v), np.vstack([f[:, :2], f[:, 1:]]))
        top = np.zeros(island.max() + 1)
        np.maximum.at(top, island, v[:, 2])
        f = f[top[island[f[:, 0]]] < 0.20]
    # Some chunky soles cross the median plane. Assign complete connected
    # pieces by their center, splitting only a joined pair at the median.
    centers = np.column_stack(
        [np.bincount(l, weights=axis) / np.bincount(l) for axis in v.T]
    )
    piece = l[f[:, 0]]
    x = centers[piece, 0]
    if continuous:
        x = np.where(piece == main, v[f, 0].mean(1), x)
    extent = np.zeros(len(centers))
    np.maximum.at(extent, l, abs(v[:, 0]))
    radius = (
        0.16 if any(c in mesh["path"].lower() for c in ("azrila", "zhuangfy")) else 0.23
    )
    f = f[
        keep[piece]
        & (x * side > 0)
        & (abs(centers[piece, 1]) < 0.23)
        & ((extent[piece] < radius) | (piece == main))
    ]
    t = np.column_stack((v, n, u))[f]
    return clip(t, -opening / 100) if opening < 0 and len(t) else t


def build():
    OUT.mkdir(exist_ok=True)
    roster = json.loads((GAME / "Table/CharacterTable.json").read_bytes())
    meshes = list((GAME / "Unity/Mesh").glob("S_actor_*_lod0_p*.obj"))
    textures = {
        p.stem.rsplit("_p", 1)[0].lower(): p
        for p in (GAME / "Unity/Texture2D").glob("*.png")
    }
    catalog = []
    for key, row in roster.items():
        if key.startswith("chr_9"):
            continue
        c = key.split("_")[-1].replace("purrche", "purrchena")
        if len(sys.argv) > 1 and c not in sys.argv[1:]:
            continue
        item = {"id": c, "name": row["engName"], "key": key, "parts": []}
        portrait = textures.get("icon_round_" + key)
        if portrait:
            shutil.copyfile(portrait, OUT / (key + ".png"))
            item["portrait"] = True
        catalog.append(item)
        if c not in RECIPES:
            item["status"] = "No separate footwear identified"
            continue
        m, d, limit, h = RECIPES[c]
        pairs = [[], []]
        for j, (model, atlas) in enumerate([(m, d)] + EXTRAS.get(c, [])):
            prefix = f"S_actor_{c}_cloth_{model:02}_lod0_p"
            p = max(
                (p for p in meshes if p.name.lower().startswith(prefix.lower())),
                key=lambda p: (p.stat().st_size, p.name),
            )
            mesh = read_mesh(p)
            part = {"mesh": p.name, "maps": {}}
            item["parts"].append(part)
            for side, parts in zip([1, -1], pairs):
                t = split(
                    mesh,
                    side,
                    limit,
                    h,
                    c in ("mimino", "pograni") or (c == "lastrite" and j == 1),
                )
                if not len(t):
                    continue
                parts.append((j, t))
            for ch in "dnp":
                src = textures.get(f"t_actor_{c}_cloth_{atlas:02}_{ch}")
                if not src:
                    if ch != "p":
                        raise FileNotFoundError(f"{c} cloth {atlas} map {ch}")
                    continue
                name = f"{c}-{atlas}-{ch}.png"
                part["maps"][ch] = [name, src.name]
                if j and any(
                    other["maps"].get(ch) == [name, src.name]
                    for other in item["parts"][:-1]
                ):
                    continue
                with Image.open(src) as im:
                    im.thumbnail((2048, 2048))
                    im.save(OUT / name, compress_level=1)
        item["sides"] = []
        for side, parts in enumerate(pairs):
            t = np.vstack([t for j, t in parts])
            if c == "jsspsi":
                from si import si_lining

                liner = si_lining(t, components)
            else:
                liner = lining(t, abs(h) / 100)
            print(
                c,
                side,
                len(t),
                t[:, :, :3].min((0, 1)).round(2),
                t[:, :, :3].max((0, 1)).round(2),
                0 if liner is None else len(liner),
                flush=True,
            )
            if liner is None:
                raise ValueError(f"No collar found for {c}, side {side}")
            parts.append((-2 if c == "jsspsi" else -1, liner))
            item["sides"].append([[j, len(a)] for j, a in parts])
            with (OUT / f"{c}-{side}.bin").open("wb") as out:
                for j, a in parts:
                    a.astype("<f4").tofile(out)
    if len(sys.argv) > 1:
        old = json.loads((OUT / "catalog.json").read_text())
        updates = {i["id"]: i for i in catalog}
        catalog = [updates.get(i["id"], i) for i in old]
    (OUT / "catalog.json").write_text(json.dumps(catalog, indent=2))


if __name__ == "__main__":
    build()

