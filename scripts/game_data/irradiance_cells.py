"""Decode HG irradiance-volume v3 cells into L1 SH probes.

Conditional reading after endfield-noclip (0BSD):
``packages/formats/src/hg/irradiance.ts`` (index, cell decode) and
``docs/game-data/irradiance.md`` (cells, spatial hash, 16-byte probes).
The repo's ``scripts/game_data/irradiance_volume.py`` keeps proven framing
only; this module applies noclip's field reading on top of it.

Index (little-endian): magic, scene-state names, state groups, payload file
names, top-level spatial hash (u32 T, u32 O, O^3 words, u32 n, n*8 bytes),
then n records of nine u32 words (key, ?, offset, storedLength, size, part0,
part1, file = w7 & 0xffff, ?), then a 20-byte-row table.

Key = x | y<<8 | z<<16 | level<<24 in 32 m units around the key origin (64
for 0x03000003, 128 for 0x03000004). A level-n cell spans 32*2^n m with
probes 0.5*4^n m apart (``probe_spacing``); levels 1 and 2 cover the map,
level 0 is sparse.
A cell is raw when storedLength == size, else an inverted LZ4 block.

Cell: u32 T, u32 O, O^3 offset words (x,y,z bytes), T^3 entries
(blockKey, probeOffset, maskLo, maskHi) x fastest. Block b is found at
(b + offset[b mod O]) mod T per axis with blockKey == bx|by<<8|bz<<16; the
64-bit mask has one bit per probe of the 4^3 block, bit index interleaving
x bits 0,3, y 1,4, z 2,5; probe address = probeOffset + 16*popcount(mask
below bit). Probe: L0 R11G11B10F, three rgba8 words (R, G, B L1 direction
xyz * 4 - 2, relative to that channel's L0; alpha = validity).
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from scripts.game_data.inverted_lz4 import decompress_inverted_lz4

CELL_SIZE = 32.0
MAGIC_ORIGIN = {0x03000003: 64, 0x03000004: 128}


@dataclass(frozen=True)
class CellRecord:
    key: int
    offset: int
    stored: int
    size: int
    file: int

    @property
    def level(self) -> int:
        return self.key >> 24

    def origin(self, key_origin: int) -> tuple[float, float, float]:
        return tuple(
            (((self.key >> s) & 255) - key_origin) * CELL_SIZE for s in (0, 8, 16)
        )


@dataclass
class IrradianceIndex:
    magic: int
    key_origin: int
    states: list[str]
    files: list[str]
    records: list[CellRecord]
    file_states: list[tuple[str, ...]]


def _utf16_list(data: bytes, o: int) -> tuple[list[str], int]:
    (n,) = struct.unpack_from("<I", data, o)
    o += 4
    out = []
    for _ in range(n):
        (bl,) = struct.unpack_from("<I", data, o)
        o += 4
        out.append(data[o : o + bl].decode("utf-16le"))
        o += bl
    return out, o


def parse_index(data: bytes) -> IrradianceIndex:
    (magic,) = struct.unpack_from("<I", data, 0)
    if magic not in MAGIC_ORIGIN:
        raise ValueError(f"irradiance index magic {magic:#x}")
    states, o = _utf16_list(data, 4)
    (ngroups,) = struct.unpack_from("<I", data, o)
    o += 4
    groups = {}
    for _ in range(ngroups):
        group, c = struct.unpack_from("<II", data, o)
        if group in groups or (group == 0) != (c == 0) or c > len(states):
            raise ValueError("irradiance state group")
        members = struct.unpack_from(f"<{c}I", data, o + 8)
        if len(set(members)) != c or any(m >= len(states) for m in members):
            raise ValueError("irradiance state members")
        groups[group] = tuple(states[m] for m in members)
        o += 8 + 4 * c
    files, o = _utf16_list(data, o)
    file_states = []
    for name in files:
        match = re.fullmatch(r"iv_(0|[1-9][0-9]*)_(?:0|[1-9][0-9]*)\.bytes", name)
        if not match or int(match[1]) not in groups:
            raise ValueError(f"irradiance payload without state group: {name}")
        file_states.append(groups[int(match[1])])
    _t, osz = struct.unpack_from("<II", data, o)
    o += 8 + osz ** 3 * 4
    (n,) = struct.unpack_from("<I", data, o)
    o += 4 + n * 8
    (n,) = struct.unpack_from("<I", data, o)
    o += 4
    records = []
    for _ in range(n):
        w = struct.unpack_from("<9I", data, o)
        o += 36
        if w[4] != w[5] + w[6] or not 0 < w[3] <= w[4]:
            raise ValueError("irradiance record lengths")
        file = w[7] & 0xFFFF
        if file >= len(files):
            raise ValueError("irradiance payload index")
        records.append(CellRecord(w[0], w[2], w[3], w[4], file))
    (n,) = struct.unpack_from("<I", data, o)
    o += 4 + n * 20
    if o != len(data):
        raise ValueError(f"irradiance index trailing bytes {len(data) - o}")
    return IrradianceIndex(magic, MAGIC_ORIGIN[magic], states, files, records, file_states)


def _half(bits: int) -> float:
    return struct.unpack("<e", struct.pack("<H", bits & 0xFFFF))[0]


def decode_probe(raw: bytes, at: int) -> tuple[list[float], list[list[float]], float]:
    """(L0 rgb, L1 per channel [x,y,z] absolute, validity) of one probe."""
    w, r, g, b = struct.unpack_from("<4I", raw, at)
    l0 = [_half((w << 4) & 0x7FF0), _half((w >> 7) & 0x7FF0), _half((w >> 17) & 0x7FE0)]
    l1 = []
    valid = 0.0
    for c, word in enumerate((r, g, b)):
        d = [((word >> s) & 255) / 255.0 * 4.0 - 2.0 for s in (0, 8, 16)]
        l1.append([v * l0[c] for v in d])
        valid += ((word >> 24) & 255) / 255.0
    return l0, l1, valid / 3.0


def iter_cell_probes(cell: bytes, spacing: float) -> Iterator[tuple[tuple[int, int, int], int]]:
    """Yield (local probe index ijk in the cell, byte address) for every stored probe."""
    t, osz = struct.unpack_from("<II", cell, 0)
    entries = 8 + osz ** 3 * 4
    for e in range(t ** 3):
        key, poff, lo, hi = struct.unpack_from("<4I", cell, entries + e * 16)
        mask = lo | (hi << 32)
        if not mask:
            continue
        bx, by, bz = key & 255, (key >> 8) & 255, (key >> 16) & 255
        n = 0
        for bit in range(64):
            if not (mask >> bit) & 1:
                continue
            lx = (bit & 1) | ((bit >> 2) & 2)
            ly = ((bit >> 1) & 1) | ((bit >> 3) & 2)
            lz = ((bit >> 2) & 1) | ((bit >> 4) & 2)
            yield (bx * 4 + lx, by * 4 + ly, bz * 4 + lz), poff + 16 * n
            n += 1


def read_cell(folder: Path, index: IrradianceIndex, rec: CellRecord, cache: dict) -> bytes:
    name = index.files[rec.file]
    fh = cache.get(name)
    if fh is None:
        fh = cache[name] = open(folder / name, "rb")
    fh.seek(rec.offset)
    stored = fh.read(rec.stored)
    if rec.stored == rec.size:
        return stored
    return decompress_inverted_lz4(stored, rec.size)


def probe_spacing(level: int) -> float:
    return 0.5 * 4 ** level
