"""Format-grounded content equivalence for exported assets and Unity documents.

Unpacking and format conversion attach container framing and physical VFS
provenance that can change between exports even when the underlying game asset
did not:

- PNG encoders vary ancillary chunks (``pHYs``, ``tEXt``, ``iTXt``, ``zTXt``,
  ``tIME``, ``sRGB``, ``gAMA``, ...), deflate compression framing, and
  per-scanline filter selection while encoding identical pixels;
- Wavefront ``.obj`` files carry ``#`` comments, and ``# AnimeStudio empty Mesh``
  markers record physical VFS ``source_offset`` / ``source_file`` / ``path_id``
  lines alongside the mesh's collision digest and counts;
- binary ``.fbx`` files carry Autodesk FBX SDK timestamps, random file/footer
  IDs, ``_p<PathID>`` document URLs, and pointer-derived object IDs
  (normalized by :func:`scripts.game_data.fbx_normalize.normalize_fbx`);
- ``.flac`` and ``.wav`` containers vary metadata blocks, encoder tags, and RIFF
  padding while carrying identical lossless PCM samples;
- ``.mp4`` muxers vary ``udta``/``meta`` encoder tags (such as ``Lavf`` version
  strings), ``free`` padding, and box creation timestamps while muxing
  identical elementary streams and sample tables;
- ``game/Unity.sqlite`` JSON documents and exporter ``*.empty.json`` /
  ``*.manifest.json`` markers record physical VFS chunk paths and byte offsets
  (``*sourceOriginalPath``, ``*sourceOffset``) under ``$animestudio``.

Every helper here fails closed: truncated, malformed, or unrecognized framing
never claims equivalence.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any

from scripts.game_data.fbx_normalize import normalize_fbx

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_CHANNELS_BY_COLOR_TYPE = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
READ_CHUNK_SIZE = 1024 * 1024

EMPTY_MARKER_PREFIX = b"# AnimeStudio empty "
EMPTY_MARKER_LOCATION_PREFIXES = (
    b"# path_id:",
    b"# source_file:",
    b"# source_offset:",
    b"# source_original_path:",
)

WAV_IGNORED_CHUNKS = frozenset({
    b"JUNK",
    b"PAD ",
    b"FLLR",
    b"LIST",
    b"id3 ",
    b"ID3 ",
    b"bext",
    b"disp",
})

MP4_ALLOWED_TOP_BOXES = frozenset({
    b"ftyp",
    b"free",
    b"skip",
    b"wide",
    b"mdat",
    b"moov",
    b"meta",
    b"udta",
    b"uuid",
})
MP4_IGNORED_BOXES = frozenset({b"free", b"skip", b"wide", b"udta", b"meta", b"uuid"})

LOCATION_JSON_KEY_RE = re.compile(r"sourceoriginalpath$|sourceoffset$", re.IGNORECASE)
LOCATION_MARKER_LINE_RE = re.compile(
    rb"^# (?:source_offset|source_original_path|source_file):[ \t]*.*(?:\r?\n)?",
    re.MULTILINE,
)


def _split_png_chunks(data: bytes) -> tuple[bytes, bytes, bytes, list[memoryview]] | None:
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        return None
    pos = 8
    ihdr: bytes | None = None
    plte = b""
    trns = b""
    saw_plte = False
    saw_trns = False
    saw_iend = False
    idat: list[memoryview] = []
    mv = memoryview(data)
    total = len(data)
    while pos + 8 <= total:
        (length,) = struct.unpack_from(">I", data, pos)
        chunk_type = data[pos + 4 : pos + 8]
        body_start = pos + 8
        body_end = body_start + length
        crc_end = body_end + 4
        if crc_end > total:
            return None
        body = mv[body_start:body_end]
        if chunk_type == b"IHDR":
            if ihdr is not None or length != 13:
                return None
            ihdr = bytes(body)
        elif chunk_type == b"PLTE":
            if saw_plte:
                return None
            saw_plte = True
            plte = bytes(body)
        elif chunk_type == b"tRNS":
            if saw_trns:
                return None
            saw_trns = True
            trns = bytes(body)
        elif chunk_type == b"IDAT":
            idat.append(body)
        elif chunk_type == b"IEND":
            saw_iend = True
            break
        elif (chunk_type[0] & 0x20) == 0:
            # Unknown critical chunk: fail closed.
            return None
        pos = crc_end
    if ihdr is None or not idat or not saw_iend:
        return None
    return ihdr, plte, trns, idat


def _unfilter_png_row(filter_type: int, raw_row: memoryview, prev_row: bytearray, bpp: int) -> bytearray | None:
    out = bytearray(raw_row)
    n = len(out)
    if filter_type == 0:
        return out
    if filter_type == 1:
        for i in range(bpp, n):
            out[i] = (out[i] + out[i - bpp]) & 0xFF
        return out
    if filter_type == 2:
        for i in range(n):
            out[i] = (out[i] + prev_row[i]) & 0xFF
        return out
    if filter_type == 3:
        for i in range(n):
            left = out[i - bpp] if i >= bpp else 0
            out[i] = (out[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        return out
    if filter_type == 4:
        for i in range(n):
            a = out[i - bpp] if i >= bpp else 0
            b = prev_row[i]
            c = prev_row[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa = abs(p - a)
            pb = abs(p - b)
            pc = abs(p - c)
            pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
            out[i] = (out[i] + pred) & 0xFF
        return out
    return None


def png_pixels_equal(b1: bytes, b2: bytes) -> bool:
    """True when two PNG byte buffers decode to identical lossless pixels."""
    if b1 == b2:
        return True
    s1 = _split_png_chunks(b1)
    if s1 is None:
        return False
    s2 = _split_png_chunks(b2)
    if s2 is None:
        return False
    ih1, pl1, tr1, id1 = s1
    ih2, pl2, tr2, id2 = s2
    if ih1 != ih2 or pl1 != pl2 or tr1 != tr2:
        return False
    width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", ih1)
    if width <= 0 or height <= 0 or comp != 0 or filt != 0:
        return False
    try:
        raw1 = zlib.decompress(b"".join(id1))
        raw2 = zlib.decompress(b"".join(id2))
    except zlib.error:
        return False
    if raw1 == raw2:
        return True
    if interlace != 0:
        # Interlaced Adam7 with differing scanline filters is not unfolded here; fail closed.
        return False
    channels = PNG_CHANNELS_BY_COLOR_TYPE.get(color_type)
    if channels is None or bit_depth not in (1, 2, 4, 8, 16):
        return False
    bpp = max(1, (channels * bit_depth + 7) // 8)
    row_bytes = (width * channels * bit_depth + 7) // 8
    stride = 1 + row_bytes
    if len(raw1) != height * stride or len(raw2) != height * stride:
        return False
    mv1 = memoryview(raw1)
    mv2 = memoryview(raw2)
    first_diff_y = -1
    for y in range(height):
        start = y * stride
        if mv1[start : start + stride] != mv2[start : start + stride]:
            # Every PNG predictor is an invertible bytewise bijection given the
            # previous unfiltered row and left bytes; at the first differing
            # row, equal filter bytes prove the unfiltered pixels differ.
            if raw1[start] == raw2[start] and raw1[start] <= 4:
                return False
            first_diff_y = y
            break
    if first_diff_y < 0:
        return True
    prev1 = bytearray(row_bytes)
    prev2 = bytearray(row_bytes)
    for y in range(height):
        start = y * stride
        u1 = _unfilter_png_row(raw1[start], mv1[start + 1 : start + stride], prev1, bpp)
        if u1 is None:
            return False
        prev1 = u1
        if y < first_diff_y:
            prev2 = u1
        else:
            u2 = _unfilter_png_row(raw2[start], mv2[start + 1 : start + stride], prev2, bpp)
            if u2 is None or u1 != u2:
                return False
            prev2 = u2
    return True


def png_files_equal(path1: Path, path2: Path) -> bool:
    """Compare two PNG files, checking their 33-byte IHDR prefix before full read."""
    try:
        with path1.open("rb") as f1, path2.open("rb") as f2:
            head1 = f1.read(33)
            head2 = f2.read(33)
            if len(head1) < 33 or len(head2) < 33:
                return False
            if head1[:8] != PNG_SIGNATURE or head2[:8] != PNG_SIGNATURE:
                return False
            if head1[12:16] == b"IHDR" and head2[12:16] == b"IHDR" and head1[16:29] != head2[16:29]:
                return False
            b1 = head1 + f1.read()
            b2 = head2 + f2.read()
    except OSError:
        return False
    return png_pixels_equal(b1, b2)


def png_pixel_identity(data: bytes) -> tuple[bytes, bytes, bytes, str] | None:
    """Canonical lossless pixel digest for disambiguating multi-instance PNGs."""
    parsed = _split_png_chunks(data)
    if parsed is None:
        return None
    ihdr, plte, trns, idat = parsed
    width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", ihdr)
    if width <= 0 or height <= 0 or comp != 0 or filt != 0 or interlace != 0:
        return None
    channels = PNG_CHANNELS_BY_COLOR_TYPE.get(color_type)
    if channels is None or bit_depth not in (1, 2, 4, 8, 16):
        return None
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error:
        return None
    bpp = max(1, (channels * bit_depth + 7) // 8)
    row_bytes = (width * channels * bit_depth + 7) // 8
    stride = 1 + row_bytes
    if len(raw) != height * stride:
        return None
    mv = memoryview(raw)
    prev = bytearray(row_bytes)
    digest = hashlib.blake2b(digest_size=16)
    for y in range(height):
        start = y * stride
        unfiltered = _unfilter_png_row(raw[start], mv[start + 1 : start + stride], prev, bpp)
        if unfiltered is None:
            return None
        digest.update(unfiltered)
        prev = unfiltered
    return ihdr, plte, trns, digest.hexdigest()


def normalize_obj_bytes(data: bytes) -> bytes:
    """Strip unpacker-only comments from Wavefront OBJ and empty-Mesh markers."""
    if data.startswith(EMPTY_MARKER_PREFIX):
        kept = [
            line.rstrip(b"\r")
            for line in data.splitlines()
            if not line.startswith(EMPTY_MARKER_LOCATION_PREFIXES)
        ]
        return b"\n".join(kept) + b"\n"
    kept = []
    has_statement = False
    for raw_line in data.splitlines():
        line = raw_line.rstrip(b"\r")
        stripped = line.lstrip()
        if stripped.startswith(b"#"):
            continue
        if stripped:
            has_statement = True
        kept.append(line)
    if not has_statement:
        return data
    return b"\n".join(kept) + b"\n"


def flac_pcm_identity_bytes(header_bytes: bytes) -> tuple[int, int, int, int, str] | None:
    """Extract lossless PCM STREAMINFO identity from the first >=42 bytes of a FLAC."""
    if len(header_bytes) < 42 or header_bytes[:4] != b"fLaC":
        return None
    if (header_bytes[4] & 0x7F) != 0:
        return None
    block_size = int.from_bytes(header_bytes[5:8], "big")
    if block_size != 34:
        return None
    streaminfo = header_bytes[8:42]
    packed = int.from_bytes(streaminfo[10:18], "big")
    sample_rate = packed >> 44
    channels = ((packed >> 41) & 0x07) + 1
    bits_per_sample = ((packed >> 36) & 0x1F) + 1
    total_samples = packed & ((1 << 36) - 1)
    pcm_md5 = streaminfo[18:34].hex()
    if sample_rate <= 0 or total_samples <= 0 or pcm_md5 == "0" * 32:
        return None
    return sample_rate, channels, bits_per_sample, total_samples, pcm_md5


def flac_pcm_identity(path: Path) -> tuple[int, int, int, int, str] | None:
    """Return the lossless decoded-audio identity stored by FLAC STREAMINFO."""
    try:
        with path.open("rb") as stream:
            header_bytes = stream.read(42)
    except OSError:
        return None
    return flac_pcm_identity_bytes(header_bytes)


def wav_pcm_identity(path: Path) -> tuple[bytes, tuple[tuple[bytes, bytes], ...], str] | None:
    """Return RIFF/WAVE format + loop chunks + PCM data digest, ignoring tag/padding chunks."""
    try:
        total = path.stat().st_size
        if total < 44:
            return None
        with path.open("rb") as stream:
            riff = stream.read(12)
            if len(riff) != 12 or riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
                return None
            pos = 12
            fmt_body: bytes | None = None
            data_digest: str | None = None
            extra_chunks: list[tuple[bytes, bytes]] = []
            while pos + 8 <= total:
                stream.seek(pos)
                hdr = stream.read(8)
                if len(hdr) < 8:
                    return None
                chunk_id = hdr[:4]
                (chunk_size,) = struct.unpack("<I", hdr[4:8])
                body_end = pos + 8 + chunk_size
                if body_end > total:
                    return None
                if chunk_id == b"fmt ":
                    if fmt_body is not None or chunk_size < 16 or chunk_size > 4096:
                        return None
                    fmt_body = stream.read(chunk_size)
                elif chunk_id == b"data":
                    if data_digest is not None:
                        return None
                    hasher = hashlib.blake2b(digest_size=16)
                    rem = chunk_size
                    while rem > 0:
                        buf = stream.read(min(READ_CHUNK_SIZE, rem))
                        if not buf:
                            return None
                        hasher.update(buf)
                        rem -= len(buf)
                    data_digest = hasher.hexdigest()
                elif chunk_id in WAV_IGNORED_CHUNKS:
                    pass
                else:
                    if chunk_size > 65536:
                        return None
                    extra_chunks.append((chunk_id, stream.read(chunk_size)))
                pos = body_end + (chunk_size & 1)
    except OSError:
        return None
    if fmt_body is None or data_digest is None:
        return None
    return fmt_body, tuple(extra_chunks), data_digest


def _normalize_mp4_container_box(box_type: bytes, payload: bytes) -> bytes | None:
    """Normalize mux timestamps and strip udta/meta/free inside moov/trak/mdia."""
    if box_type in (b"mvhd", b"tkhd", b"mdhd"):
        if len(payload) < 20:
            return None
        buf = bytearray(payload)
        version = buf[0]
        if version == 0:
            buf[4:12] = b"\x00" * 8
        elif version == 1:
            if len(buf) < 28:
                return None
            buf[4:20] = b"\x00" * 16
        else:
            return None
        return bytes(buf)
    if box_type not in (b"moov", b"trak", b"mdia", b"minf"):
        return payload
    pos = 0
    total = len(payload)
    children: list[bytes] = []
    while pos + 8 <= total:
        (size32,) = struct.unpack_from(">I", payload, pos)
        child_type = payload[pos + 4 : pos + 8]
        hdr_len = 8
        if size32 == 1:
            if pos + 16 > total:
                return None
            (box_size,) = struct.unpack_from(">Q", payload, pos + 8)
            hdr_len = 16
        elif size32 == 0:
            box_size = total - pos
        else:
            box_size = size32
        if box_size < hdr_len or pos + box_size > total:
            return None
        if child_type not in MP4_IGNORED_BOXES:
            norm_child = _normalize_mp4_container_box(child_type, payload[pos + hdr_len : pos + box_size])
            if norm_child is None:
                return None
            children.append(struct.pack(">I4s", 8 + len(norm_child), child_type) + norm_child)
        pos += box_size
    if pos != total:
        return None
    return b"".join(children)


def mp4_stream_identity(path: Path) -> tuple[bytes, tuple[tuple[int, str], ...], str] | None:
    """Return ISO BMFF elementary stream + track sample-table identity, ignoring muxer tags."""
    try:
        total = path.stat().st_size
        if total < 24:
            return None
        with path.open("rb") as stream:
            pos = 0
            ftyp_body: bytes | None = None
            moov_digest: str | None = None
            mdats: list[tuple[int, str]] = []
            while pos + 8 <= total:
                stream.seek(pos)
                hdr = stream.read(16)
                if len(hdr) < 8:
                    return None
                (size32,) = struct.unpack(">I", hdr[:4])
                box_type = hdr[4:8]
                if box_type not in MP4_ALLOWED_TOP_BOXES:
                    return None
                hdr_len = 8
                if size32 == 1:
                    if len(hdr) < 16:
                        return None
                    (box_size,) = struct.unpack(">Q", hdr[8:16])
                    hdr_len = 16
                elif size32 == 0:
                    box_size = total - pos
                else:
                    box_size = size32
                if box_size < hdr_len or pos + box_size > total:
                    return None
                body_size = box_size - hdr_len
                stream.seek(pos + hdr_len)
                if box_type == b"ftyp":
                    if ftyp_body is not None or body_size > 4096:
                        return None
                    ftyp_body = stream.read(body_size)
                elif box_type == b"moov":
                    if moov_digest is not None or body_size > (64 << 20):
                        return None
                    norm_moov = _normalize_mp4_container_box(b"moov", stream.read(body_size))
                    if norm_moov is None:
                        return None
                    moov_digest = hashlib.blake2b(norm_moov, digest_size=16).hexdigest()
                elif box_type == b"mdat":
                    hasher = hashlib.blake2b(digest_size=16)
                    rem = body_size
                    while rem > 0:
                        chunk = stream.read(min(READ_CHUNK_SIZE, rem))
                        if not chunk:
                            return None
                        hasher.update(chunk)
                        rem -= len(chunk)
                    mdats.append((body_size, hasher.hexdigest()))
                pos += box_size
            if pos != total:
                return None
    except OSError:
        return None
    if ftyp_body is None or moov_digest is None or not mdats:
        return None
    return ftyp_body, tuple(mdats), moov_digest


def without_unpacker_location(document: bytes) -> Any:
    """Strip unpacker VFS chunk paths/offsets from Unity JSON or empty-Mesh markers."""
    try:
        value = json.loads(document)
    except (UnicodeDecodeError, ValueError):
        if document.startswith(EMPTY_MARKER_PREFIX):
            return LOCATION_MARKER_LINE_RE.sub(b"", document.replace(b"\r\n", b"\n"))
        return None

    if not isinstance(value, dict) or not (
        "$animestudio" in value or "animeStudio" in value or str(value.get("schema") or "").startswith("animestudio.")
    ):
        return None

    def strip(item: Any) -> Any:
        if isinstance(item, dict):
            return {k: strip(v) for k, v in item.items() if not LOCATION_JSON_KEY_RE.search(k)}
        if isinstance(item, list):
            return [strip(v) for v in item]
        return item

    return strip(value)


def unpacker_location_only_bytes(old_bytes: bytes, new_bytes: bytes) -> bool:
    """True when two Unity JSON documents or empty-Mesh markers differ only in VFS location."""
    if old_bytes == new_bytes:
        return True
    stripped_old = without_unpacker_location(old_bytes)
    if stripped_old is None:
        return False
    stripped_new = without_unpacker_location(new_bytes)
    if stripped_new is None:
        return False
    return stripped_old == stripped_new


def unity_location_stripped_digest(document: bytes) -> str | None:
    """Canonical SHA256 of a Unity JSON document with VFS location fields removed."""
    stripped = without_unpacker_location(document)
    if stripped is None:
        return None
    canonical = json.dumps(stripped, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def asset_semantic_digest(
    extension: str,
    *,
    path: Path | None = None,
    raw_bytes: bytes | None = None,
) -> str:
    """Return a format-normalized content digest for relocation/equivalence matching."""
    ext = extension.lower()
    if ext == ".fbx":
        data = raw_bytes if raw_bytes is not None else (path.read_bytes() if path is not None else None)
        if data is None:
            return ""
        return "fbx:" + hashlib.blake2b(normalize_fbx(data), digest_size=16).hexdigest()
    if ext == ".obj":
        data = raw_bytes if raw_bytes is not None else (path.read_bytes() if path is not None else None)
        if data is None:
            return ""
        return "obj:" + hashlib.blake2b(normalize_obj_bytes(data), digest_size=16).hexdigest()
    if ext == ".png":
        data = raw_bytes if raw_bytes is not None else (path.read_bytes() if path is not None else None)
        if data is None:
            return ""
        ident = png_pixel_identity(data)
        if ident is not None:
            ihdr, plte, trns, px_hash = ident
            meta = hashlib.blake2b(ihdr + b"|" + plte + b"|" + trns, digest_size=8).hexdigest()
            return f"png:{meta}:{px_hash}"
        return "raw:" + hashlib.blake2b(data, digest_size=16).hexdigest()
    if ext == ".flac":
        ident_flac = (
            flac_pcm_identity_bytes(raw_bytes[:42])
            if raw_bytes is not None
            else (flac_pcm_identity(path) if path is not None else None)
        )
        if ident_flac is not None:
            sr, ch, bps, samples, md5 = ident_flac
            return f"flac:{sr}:{ch}:{bps}:{samples}:{md5}"
    if ext == ".wav" and path is not None:
        ident_wav = wav_pcm_identity(path)
        if ident_wav is not None:
            fmt, extras, data_hash = ident_wav
            extra_hash = hashlib.blake2b(repr(extras).encode("latin1"), digest_size=8).hexdigest()
            return f"wav:{fmt.hex()}:{extra_hash}:{data_hash}"
    if ext == ".mp4" and path is not None:
        ident_mp4 = mp4_stream_identity(path)
        if ident_mp4 is not None:
            ftyp, mdats, moov_hash = ident_mp4
            return f"mp4:{ftyp.hex()}:{mdats!r}:{moov_hash}"
    if raw_bytes is not None:
        return "raw:" + hashlib.blake2b(raw_bytes, digest_size=16).hexdigest()
    if path is not None:
        hasher = hashlib.blake2b(digest_size=16)
        with path.open("rb") as f:
            while True:
                chunk = f.read(READ_CHUNK_SIZE)
                if not chunk:
                    break
                hasher.update(chunk)
        return "raw:" + hasher.hexdigest()
    return ""


def asset_contents_equivalent(
    extension: str,
    *,
    old_path: Path | None = None,
    new_path: Path | None = None,
    old_bytes: bytes | None = None,
    new_bytes: bytes | None = None,
) -> bool:
    """True when two exported media assets have identical decoded/semantic game content."""
    ext = extension.lower()
    try:
        if ext == ".png":
            if old_bytes is not None and new_bytes is not None:
                return png_pixels_equal(old_bytes, new_bytes)
            if old_path is not None and new_path is not None:
                return png_files_equal(old_path, new_path)
            return False
        if ext == ".obj":
            b1 = old_bytes if old_bytes is not None else (old_path.read_bytes() if old_path is not None else None)
            b2 = new_bytes if new_bytes is not None else (new_path.read_bytes() if new_path is not None else None)
            return b1 is not None and b2 is not None and normalize_obj_bytes(b1) == normalize_obj_bytes(b2)
        if ext == ".fbx":
            if old_bytes is not None and new_bytes is not None and len(old_bytes) != len(new_bytes):
                return False
            if old_path is not None and new_path is not None and old_path.stat().st_size != new_path.stat().st_size:
                return False
            b1 = old_bytes if old_bytes is not None else (old_path.read_bytes() if old_path is not None else None)
            b2 = new_bytes if new_bytes is not None else (new_path.read_bytes() if new_path is not None else None)
            return b1 is not None and b2 is not None and len(b1) == len(b2) and normalize_fbx(b1) == normalize_fbx(b2)
        if ext == ".flac":
            id1 = (
                flac_pcm_identity_bytes(old_bytes[:42])
                if old_bytes is not None
                else (flac_pcm_identity(old_path) if old_path is not None else None)
            )
            id2 = (
                flac_pcm_identity_bytes(new_bytes[:42])
                if new_bytes is not None
                else (flac_pcm_identity(new_path) if new_path is not None else None)
            )
            if id1 is not None and id2 is not None:
                return id1 == id2
        if ext == ".wav" and old_path is not None and new_path is not None:
            w1 = wav_pcm_identity(old_path)
            w2 = wav_pcm_identity(new_path)
            if w1 is not None and w2 is not None:
                return w1 == w2
        if ext == ".mp4" and old_path is not None and new_path is not None:
            m1 = mp4_stream_identity(old_path)
            m2 = mp4_stream_identity(new_path)
            if m1 is not None and m2 is not None:
                return m1 == m2
    except OSError:
        return False
    return False
