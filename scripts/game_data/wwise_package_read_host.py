"""Original package read completion on real Windows reads, without engine Init.

Offline host for the selected AkSoundEngine build. It runs the authenticated
default I/O read completion (and through it the descriptor/transfer transform
leaf and aligned media XOR) as the APC of genuine ``ReadFileEx`` reads issued on
read-only overlapped handles. The issuing batch is not executed: it allocates
its cookie through engine memory hooks that this host does not install. The
host issues the same call the reviewed batch issues (descriptor handle,
transfer buffer, requested bytes, OVERLAPPED position and back-pointer) from
the contract layouts, so only completion-side behaviour is original.

Requires the decoder-provider gate (with package read/transform) to validate
the selected GameAssembly/metadata/AkSoundEngine triple, and an explicit
private copy of that AkSoundEngine.dll whose SHA-256 equals the contract pin.
"""
from __future__ import annotations

import ctypes
import hashlib
from pathlib import Path

from scripts.game_data.wwise_decoder_provider_native import load_validated_decoder_provider_contract

SCHEMA = 'endfield.wwise-package-read-host.v1'
GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING = 0x80000000, 1, 3
FILE_FLAG_OVERLAPPED, INVALID_HANDLE = 0x40000000, ctypes.c_void_p(-1).value
OVERLAPPED_BYTES, DESCRIPTOR_BYTES, TRANSFER_BYTES, COOKIE_BYTES = 32, 64, 48, 16
PRIMARY_IO_BYTES = 0x60
# The misaligned leading branch finishes its current DWORD even past the
# transform length (up to 3 bytes); every buffer keeps a guard after it.
GUARD_BYTES = 8


class PackageHostError(RuntimeError):
    pass


def _rva(value):
    return int(value, 16)


class OriginalPackageRead:
    """Bind the original read completion from a validated private DLL copy."""

    def __init__(self, *, gameassembly, metadata, ak_sound_engine, original_ak):
        contract, audit = load_validated_decoder_provider_contract(
            gameassembly=Path(gameassembly), metadata=Path(metadata),
            ak_sound_engine=Path(ak_sound_engine), include_read=True)
        read_gate = audit.get('packageReadGate', {})
        transform_gate = read_gate.get('packageTransformGate', {})
        if contract is None or read_gate.get('status') != 'validated' or transform_gate.get('status') != 'validated':
            raise PackageHostError('package read native gate ' + audit.get('status', 'missing') + ': '
                                   + str(audit.get('detail') or read_gate.get('detail') or transform_gate.get('detail'))[:320])
        if original_ak is None or not Path(original_ak).is_file():
            raise PackageHostError('explicit private original DLL copy required')
        original_ak = Path(original_ak).resolve()
        if original_ak == Path(ak_sound_engine).resolve():
            raise PackageHostError('private original DLL copy must not be the selected installed file')
        pin = contract['nativeInputs']
        if (hashlib.sha256(original_ak.read_bytes()).hexdigest() != pin['akSoundEngineSha256'].casefold()
                or original_ak.stat().st_size != pin['akSoundEngineFileSize']):
            raise PackageHostError('private original DLL differs from selected package input')
        if not hasattr(ctypes, 'WinDLL') or ctypes.sizeof(ctypes.c_void_p) != 8:
            raise PackageHostError('original package read requires Windows x64')
        self.read, self.transform = read_gate['contract'], transform_gate['contract']
        if self.read['nativeInputs'] != pin or self.transform['nativeInputs'] != pin:
            raise PackageHostError('read/transform owners differ from selected inputs')
        groups = {group['key']: group for group in self.read['nativeGroups']}
        self.completion_rva = _rva(groups['defaultIoReadCompletion']['entryRva'])
        self.leaf_rva = _rva(self.read['transformLeaf']['entryRva'])
        self.transform_rva = _rva(self.read['transformLeaf']['targetRva'])
        self.audit = {'status': audit['status'], 'nativeInputs': pin,
                      'readContract': self.read['schema'], 'transformContract': self.transform['schema'],
                      'completionRva': hex(self.completion_rva), 'transformLeafRva': hex(self.leaf_rva),
                      'alignedTransformRva': hex(self.transform_rva)}
        self.dll = ctypes.WinDLL(str(original_ak))
        self.base = self.dll._handle
        self._bind_windows()

    def _bind_windows(self):
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        p, u = ctypes.c_void_p, ctypes.c_uint32
        k.CreateFileW.restype, k.CreateFileW.argtypes = p, [ctypes.c_wchar_p, u, u, p, u, u, p]
        k.ReadFileEx.restype, k.ReadFileEx.argtypes = ctypes.c_int, [p, p, u, p, p]
        k.CloseHandle.restype, k.CloseHandle.argtypes = ctypes.c_int, [p]
        k.SleepEx.restype, k.SleepEx.argtypes = u, [u, ctypes.c_int]
        k.GetFileSizeEx.restype, k.GetFileSizeEx.argtypes = ctypes.c_int, [p, ctypes.POINTER(ctypes.c_int64)]
        self.kernel = k

    def open(self, path):
        handle = self.kernel.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ, None,
                                         OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
        if handle in (None, INVALID_HANDLE):
            raise PackageHostError(f'read-only overlapped open failed: {ctypes.get_last_error()}: {path}')
        size = ctypes.c_int64()
        if not self.kernel.GetFileSizeEx(handle, ctypes.byref(size)):
            self.kernel.CloseHandle(handle)
            raise PackageHostError(f'file size query failed: {ctypes.get_last_error()}')
        return handle, size.value

    def close(self, handle):
        self.kernel.CloseHandle(handle)

    def run_transfers(self, handle, *, entry_offset, key_low, transfers, encrypted=True,
                      fill=0xA5, timeout_ms=10000):
        """Issue one ``ReadFileEx`` per (relative position, requested bytes, transform bytes).

        Each completion is the original routine. Returns per-transfer rows with
        the OS error/actual count, the native callback status and the final
        buffer bytes. ``entry_offset`` is the entry's absolute file position.
        """
        if not 0 <= entry_offset <= 0xffffffff or not 0 <= key_low <= 0xffffffff:
            raise PackageHostError('descriptor offset/key outside DWORD ABI')
        if not 0 < len(transfers) <= 4096:
            raise PackageHostError('transfer count outside host bound')
        d = self.read['descriptorLayout']
        t, ov_layout, cookie_layout = self.read['transferLayout'], self.read['overlappedLayout'], self.read['cookieLayout']
        flag = self.read['transformLeaf']['encryptionFlagOffset']
        keep, rows, done = [], [], {}
        descriptor = ctypes.create_string_buffer(DESCRIPTOR_BYTES)
        primary = ctypes.create_string_buffer(PRIMARY_IO_BYTES)
        cookie = ctypes.create_string_buffer(COOKIE_BYTES)
        ctypes.c_void_p.from_buffer(descriptor, self.read['descriptorHandleOffset']).value = handle
        ctypes.c_uint32.from_buffer(descriptor, d['byteOffset']).value = entry_offset
        ctypes.c_uint32.from_buffer(descriptor, d['keyLow']).value = key_low
        ctypes.c_uint8.from_buffer(descriptor, flag).value = 1 if encrypted else 0
        ctypes.c_void_p.from_buffer(cookie, cookie_layout['primaryIo']).value = ctypes.addressof(primary)
        ctypes.c_void_p.from_buffer(cookie, cookie_layout['descriptor']).value = ctypes.addressof(descriptor)
        before_descriptor = descriptor.raw

        @ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
        def callback(transfer, status):
            index = by_address.get(transfer)
            if index is None or index in done:
                done.setdefault('errors', []).append('foreign or repeated transfer callback')
                return
            ov = overlapped[index]
            done[index] = {'status': status, 'osStatus': ctypes.c_uint64.from_buffer(ov, 0).value,
                           'osBytes': ctypes.c_uint64.from_buffer(ov, 8).value}

        completion = ctypes.cast(self.base + self.completion_rva, ctypes.c_void_p)
        overlapped, by_address, buffers, issued = [], {}, [], []
        for index, (position, requested, transform_bytes) in enumerate(transfers):
            if position < 0 or not 0 < requested <= 64 << 20 or not 0 <= transform_bytes <= requested:
                raise PackageHostError('transfer extent outside host bound')
            buffer = ctypes.create_string_buffer(bytes([fill]) * (requested + GUARD_BYTES), requested + GUARD_BYTES)
            transfer = ctypes.create_string_buffer(TRANSFER_BYTES)
            ov = ctypes.create_string_buffer(OVERLAPPED_BYTES)
            absolute = entry_offset + position
            ctypes.c_uint64.from_buffer(transfer, t['filePosition']).value = absolute
            ctypes.c_uint32.from_buffer(transfer, t['requestedBytes']).value = requested
            ctypes.c_uint32.from_buffer(transfer, t['transformBytes']).value = transform_bytes
            ctypes.c_void_p.from_buffer(transfer, t['buffer']).value = ctypes.addressof(buffer)
            ctypes.c_void_p.from_buffer(transfer, t['callback']).value = ctypes.cast(callback, ctypes.c_void_p).value
            ctypes.c_void_p.from_buffer(transfer, t['cookie']).value = ctypes.addressof(cookie)
            ctypes.c_uint32.from_buffer(ov, ov_layout['positionLow']).value = absolute & 0xffffffff
            ctypes.c_uint32.from_buffer(ov, ov_layout['positionHigh']).value = absolute >> 32
            ctypes.c_void_p.from_buffer(ov, ov_layout['transfer']).value = ctypes.addressof(transfer)
            keep += [buffer, transfer, ov]
            overlapped.append(ov)
            buffers.append(buffer)
            by_address[ctypes.addressof(transfer)] = index
            if self.kernel.ReadFileEx(handle, buffer, requested, ov, completion):
                issued.append(index)
            else:
                done[index] = {'status': None, 'issueError': ctypes.get_last_error()}
        waited = 0
        while any(index not in done for index in issued) and waited < timeout_ms:
            self.kernel.SleepEx(50, True)
            waited += 50
        missing = [index for index in issued if index not in done]
        if missing or done.get('errors'):
            raise PackageHostError(f'original completion did not finish every read: missing={missing[:8]}, '
                                   f'errors={done.get("errors", [])[:4]}')
        if descriptor.raw != before_descriptor or primary.raw != bytes(PRIMARY_IO_BYTES):
            raise PackageHostError('original completion changed descriptor or out-of-pool primary state')
        for index, (position, requested, transform_bytes) in enumerate(transfers):
            rows.append({'position': position, 'requestedBytes': requested, 'transformBytes': transform_bytes,
                         **done[index], 'bytes': buffers[index].raw[:requested],
                         'guard': buffers[index].raw[requested:]})
        del callback
        return rows


def private_copy(installed: Path, work_dir: Path) -> Path:
    """Copy the selected DLL into the host's own work directory (never the game folder)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    target = work_dir / 'AkSoundEngine.original.dll'
    data = Path(installed).read_bytes()
    if not target.is_file() or target.read_bytes() != data:
        target.write_bytes(data)
    return target


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def run_entry_cohort(host, handle, *, entry_offset, key_low, clear_reference, chunk=65536):
    """Full-span and chunked original reads of one entry against an offline clear reference."""
    length = len(clear_reference)
    whole = host.run_transfers(handle, entry_offset=entry_offset, key_low=key_low,
                               transfers=[(0, length, length)])[0]
    spans = [(position, min(chunk, length - position), min(chunk, length - position))
             for position in range(0, length, chunk)]
    pieces = host.run_transfers(handle, entry_offset=entry_offset, key_low=key_low, transfers=spans)
    chunked = b''.join(row['bytes'] for row in pieces)
    return {'byteLength': length, 'wholeStatus': whole['status'], 'wholeOsStatus': whole['osStatus'],
            'wholeOsBytes': whole['osBytes'], 'wholeClearSha256': _sha(whole['bytes']),
            'wholeEqualsOffline': whole['bytes'] == clear_reference,
            'chunkBytes': chunk, 'chunkCount': len(spans),
            'chunkStatuses': sorted({row['status'] for row in pieces}),
            'chunkOsBytesComplete': all(row['osStatus'] == 0 and row['osBytes'] == row['requestedBytes'] for row in pieces),
            'chunkedEqualsOffline': chunked == clear_reference, 'clear': whole['bytes']}


def run_short_cohort(host, truncated_path, *, key_low, requested, available, fill=0xA5):
    """Original completion of a successful short OS read and of a read wholly past EOF."""
    handle, size = host.open(truncated_path)
    try:
        if size != available:
            raise PackageHostError('truncated file size differs from selected extent')
        short, eof = host.run_transfers(handle, entry_offset=0, key_low=key_low, fill=fill,
                                        transfers=[(0, requested, requested), (available + 4096, 4096, 4096)])
    finally:
        host.close(handle)
    return short, eof


def leading_overrun(position, transform_bytes):
    """Bytes the native misaligned leading loop writes past ``transform_bytes``."""
    return max(0, (-position) % 4 - transform_bytes)


def position_cohort(host, encoded_path, *, key_low, clear, spans):
    """(position, transform length) reads of one entry file against its clear WEM.

    Each read requests 8 bytes more than it transforms, so bytes the original
    writes beyond the transform length are visible: they must equal the clear
    WEM up to the end of the starting DWORD and the encoded bytes after it.
    """
    encoded = Path(encoded_path).read_bytes()
    handle, _ = host.open(encoded_path)
    try:
        rows = host.run_transfers(handle, entry_offset=0, key_low=key_low,
                                  transfers=[(p, n + 8, n) for p, n in spans])
    finally:
        host.close(handle)
    counts = {'aligned': [0, 0], 'unaligned': [0, 0], 'overrunReads': 0, 'overrunBytes': 0, 'maxOverrun': 0}
    for (position, length), row in zip(spans, rows):
        kind = 'aligned' if position % 4 == 0 else 'unaligned'
        over = leading_overrun(position, length)
        tail = position + length
        expected = clear[position:tail + over] + encoded[tail + over:tail + 8]
        counts[kind][1] += 1
        counts[kind][0] += row['status'] == 1 and row['bytes'] == expected
        if over and row['bytes'][length:length + over] != encoded[tail:tail + over]:
            counts['overrunReads'] += 1
            counts['overrunBytes'] += over
            counts['maxOverrun'] = max(counts['maxOverrun'], over)
    return counts


def short_read_row(host, work, *, key, encoded, clear):
    """Truncate one entry to an odd 3/5 prefix; read the full requested span and one span past EOF."""
    from scripts.game_data.wwise_package import decrypt_vfs_bytes
    key_low = key & 0xffffffff
    available = (len(encoded) * 3 // 5) | 1
    truncated = work / f'{key}.truncated'
    truncated.write_bytes(encoded[:available])
    short, eof = run_short_cohort(host, truncated, key_low=key_low, requested=len(encoded), available=available)
    model = bytearray(encoded[:available] + b'\xa5' * (len(encoded) - available))
    decrypt_vfs_bytes(model, 0, len(model), key_low)
    return {'key': key, 'byteLength': len(encoded), 'availableBytes': available,
            'shortStatus': short['status'], 'shortOsStatus': short['osStatus'], 'shortOsBytes': short['osBytes'],
            'shortHeadEqualsWem': short['bytes'][:available] == clear[:available],
            'shortTailEqualsWem': short['bytes'][available:] == clear[available:],
            'shortIsRequestedSpanTransform': short['bytes'] == bytes(model),
            'eofStatus': eof['status'], 'eofOsStatus': eof['osStatus'], 'eofOsBytes': eof['osBytes'],
            'eofBufferUnchanged': eof['bytes'] == b'\xa5' * len(eof['bytes'])}


def summarize(rows, short_rows, positions):
    return {'entries': len(rows),
            'clearEqualsOffline': sum(r['wholeEqualsOffline'] and r['chunkedEqualsOffline'] for r in rows),
            'riffExtentExact': sum(r['riffExtentExact'] for r in rows),
            'decodedPcm': sum('nativePcm' in r for r in rows),
            'pcmCompared': sum('pcmEqual' in r for r in rows),
            'pcmEqual': sum(r.get('pcmEqual') is True for r in rows),
            'shortReadUnreconciled': bool(short_rows) and all(
                r['shortStatus'] == 1 and r['shortOsStatus'] == 0 and r['shortOsBytes'] == r['availableBytes']
                and r['shortIsRequestedSpanTransform'] and not r['shortTailEqualsWem'] for r in short_rows),
            'eofNotTransformed': bool(short_rows) and all(
                r['eofStatus'] != 1 and r['eofOsBytes'] == 0 and r['eofBufferUnchanged'] for r in short_rows),
            'positions': positions}


def _ledger_packages(ledger):
    import gzip
    import json
    rows = {}
    with gzip.open(ledger, 'rt', encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            if str(row.get('virtualPath', '')).lower().endswith('.pck') and row.get('physicalChunkSource') != 'missing':
                if row.get('encrypted') is not False or row.get('status') != 'verified':
                    raise PackageHostError(f'package row not verified/unencrypted: {row.get("virtualPath")}')
                rows[row['virtualPath']] = row
    return rows


def main(argv=None):
    import argparse
    import json
    import random
    import struct
    import subprocess
    from scripts.common import ROOT
    from scripts.game_data.wwise_package import decrypt_vfs_bytes, read_header
    from scripts.webui.audio.semantics.package_decode_witness import pcm_receipt

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('gameassembly', 'metadata', 'ak-sound-engine', 'vfs-ledger', 'audio-index', 'decoder', 'comparison-decoder'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--package', action='append', required=True, help='virtual .pck path; repeatable')
    parser.add_argument('--per-codec', type=int, default=3)
    parser.add_argument('--work-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    work = args.work_dir.resolve()
    if not (work.is_relative_to(ROOT / 'tmp') or work.is_relative_to(ROOT / 'reports')):
        parser.error('work dir must be under tmp/ or reports/')
    host = OriginalPackageRead(gameassembly=args.gameassembly, metadata=args.metadata,
                               ak_sound_engine=args.ak_sound_engine,
                               original_ak=private_copy(args.ak_sound_engine, work / 'dll'))
    packages = _ledger_packages(args.vfs_ledger)
    exported = {}
    for row in json.loads(args.audio_index.read_bytes())['entries']:
        exported.setdefault(row['id'], []).append(row)
    export_root = args.audio_index.resolve().parents[3]

    def run(command):
        result = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise PackageHostError(f'offline decoder failed: {result.stderr[-300:]}')

    rows, largest = [], None
    for sub in ('wem', 'wav', 'short'):
        (work / sub).mkdir(parents=True, exist_ok=True)
    for virtual in args.package:
        package = packages[virtual]
        path = Path(package['physicalChunkPath'])
        with open(path, 'rb') as stream:
            header = read_header(stream, package['length'])
            chosen, quota = [], {}
            for entry in header['entries']:
                if entry.sector == 'banks' or entry.byte_length >= 8 << 20:
                    continue
                stream.seek(package['offset'] + entry.byte_offset)
                head = bytearray(stream.read(24))
                decrypt_vfs_bytes(head, 0, 24, entry.key & 0xffffffff)
                tag = struct.unpack_from('<H', head, 20)[0]
                slot = (entry.sector, tag)
                if quota.get(slot, 0) < args.per_codec and (entry.sector == 'externals' or str(entry.key) in exported):
                    quota[slot] = quota.get(slot, 0) + 1
                    chosen.append((entry, tag))
            handle, _ = host.open(path)
            try:
                for entry, tag in chosen:
                    absolute = package['offset'] + entry.byte_offset
                    stream.seek(absolute)
                    encoded = stream.read(entry.byte_length)
                    offline = bytearray(encoded)
                    decrypt_vfs_bytes(offline, 0, len(offline), entry.key & 0xffffffff)
                    cohort = run_entry_cohort(host, handle, entry_offset=absolute, key_low=entry.key & 0xffffffff,
                                              clear_reference=bytes(offline))
                    clear = cohort.pop('clear')
                    row = {'package': virtual, 'sector': entry.sector, 'key': entry.key, 'codecTag': hex(tag),
                           'encodedSha256': _sha(encoded), **cohort,
                           'riffExtentExact': clear[:4] == b'RIFF' and struct.unpack_from('<I', clear, 4)[0] + 8 == len(clear)}
                    stem = f'{entry.sector}-{entry.key}'
                    wem, native_wav = work / 'wem' / f'{stem}.wem', work / 'wav' / f'{stem}.native.wav'
                    wem.write_bytes(clear)
                    run([args.decoder, '-i', '-o', native_wav, wem])
                    row['nativePcm'] = pcm_receipt(native_wav)
                    candidates = exported.get(str(entry.key), [])
                    if len(candidates) == 1:
                        export_wav = work / 'wav' / f'{stem}.export.wav'
                        # ``src`` is served-path shaped: '/<export folder>/game/Audio/...'.
                        source = export_root.joinpath(*Path(candidates[0]['src'].lstrip('/')).parts[1:])
                        run([args.comparison_decoder, '-v', 'error', '-y', '-i', source, '-c:a', 'pcm_s16le', export_wav])
                        row.update(exportFile=candidates[0]['rel'], exportPcm=pcm_receipt(export_wav))
                        row['pcmEqual'] = row['nativePcm'] == row['exportPcm']
                    rows.append(row)
                    if largest is None or len(encoded) > len(largest[1]):
                        largest = (entry.key, encoded, clear)
            finally:
                host.close(handle)
    if largest is None:
        parser.error('no entries selected')
    key, encoded, clear = largest
    short_rows = [short_read_row(host, work / 'short', key=key, encoded=encoded, clear=clear)]
    full = work / 'short' / f'{key}.encoded'
    full.write_bytes(encoded)
    rng = random.Random(7)
    spans = []
    for _ in range(200):
        position = rng.randrange(0, len(encoded) - 16)
        spans.append((position, rng.randrange(1, min(9000, len(encoded) - position - 8) + 1)))
    spans += [(p, n) for p in (1, 2, 3, 5, 6, 7) for n in range(8)]
    positions = {'key': key, **position_cohort(host, full, key_low=key & 0xffffffff, clear=clear, spans=spans)}
    report = {'schema': SCHEMA, 'audit': host.audit, 'entries': rows, 'shortRead': short_rows,
              'summary': summarize(rows, short_rows, positions)}
    (work / 'package_read_host.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print(json.dumps(report['summary']))
    summary = report['summary']
    passed = (summary['clearEqualsOffline'] == summary['riffExtentExact'] == summary['decodedPcm'] == len(rows)
              and summary['pcmEqual'] == summary['pcmCompared'] and summary['shortReadUnreconciled']
              and summary['eofNotTransformed']
              and all(ok == total for ok, total in (positions['aligned'], positions['unaligned'])))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
