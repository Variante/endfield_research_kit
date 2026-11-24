"""Selected Wwise file-package lookup: one merged sorted table per key family.

This gate reuses the decoder-provider validator's opened images. Computed keys
are conditional static identities; they never admit a captured lookup result.

What the contract (`wwise_external_package_native.json`, schema v4) proves on
the selected AkSoundEngine, byte-for-byte and with every call, import, slot and
RIP-relative edge re-derived from instruction operands:

- The default I/O initializer installs the primary and I/O address points in
  the lookup context and initializes the lookup table object inside it. Primary
  slots 32/40/56 are package admission, removal and descriptor lookup; I/O slot
  40 is the batch dispatcher, which calls primary slot 56 under the context lock.
- Lookup keeps no package list walk. Company 0 requests key the DWORD file ID,
  or for bank codecs 0/30/31 with a name the key derived from that name, and
  search the bank table (bank codecs) or the sound table. Company 1 requests
  hash the UTF-16 path (or the `%u.wem` text of the file ID) to UTF-8, fold
  ASCII A-Z and take FNV-1 64, then search the external table. Each table is a
  single array sorted ascending by unsigned key then language word; the search
  is a lower bound followed by a scan of all equal rows that keeps the first
  row with the strictly greatest package index. The language is the table's
  current language when the request flags ask for it, otherwise 0. A miss
  returns 66 and descriptor allocation failure 52; a hit fills the descriptor
  from the row (length, start block, block bytes, byte offset, key low word,
  the package's encryption byte and pointer) and takes a package reference.
- Admission loads the header, remaps the package's language words to
  registered ids, qsorts each new row set with the same order the search
  assumes, appends the package to the index array, stamps the new index into
  its rows and merges them into the tables; a dirty index array is compacted
  in order first, so live packages keep relative index order. The package is
  prepended to the loaded list (head/tail/count), which only removal walks.
  Removal finds the package by id, purges its rows by index and releases the
  slot. Hence among equal rows the most recently admitted live package wins.

Not proven here: the bodies listed as `unclaimedBody` (name-key derivation,
file-id formatting, qsort, numeric purge, language-name registration), the
transform body behind the header-load edge (owned by the transform contract),
and the game's runtime load order and current language.
"""
from __future__ import annotations

import struct
from pathlib import Path
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.wwise_source_queue_native import validate_native_group_windows, validate_native_group_declarations
from scripts.game_data import wwise_owner_carrier_native as carrier
from scripts.game_data import wwise_decoder_provider_native as preparation

CONTRACT_PATH = CONTRACTS_DIR / 'wwise_external_package_native.json'
SCHEMA = 'endfield.wwise-external-package-native.v4'

GROUPS = frozenset({
    'defaultIoInitialization', 'defaultIoBatchDispatch', 'packageDescriptorLookup', 'numericRowLookup',
    'numericRowSearch', 'externalRowSearch', 'packageByIndex', 'externalPathHash', 'packageAdmission',
    'packageIndexAllocation', 'packageTableMerge', 'numericRowMerge', 'externalRowMerge', 'numericRowOrder',
    'externalRowOrder', 'packageHeaderLoad', 'packageTableAssignment', 'packageLanguageSelection',
    'packageLanguageMap', 'currentLanguageSelection', 'currentLanguageCommand', 'packageRemoval',
    'packageRowPurge', 'packageIndexOf', 'packageSlotRelease', 'currentLanguageName',
    'languageObserverRegistration'})
SEARCH_RULES = {'rowOrder': 'ascending-unsigned-key-then-language', 'search': 'lowerBoundThenEqualScan',
                'tieBreak': 'highestPackageIndex', 'tieReplacement': 'strictlyGreater',
                'packageIndexAssignment': 'appendThenOrderPreservingCompaction'}


def load_package_contract(path: Path = CONTRACT_PATH) -> dict:
    value, _ = preparation.read_package_chain_contract(path,schema=SCHEMA,label='wwise-external-package')
    return value


def _import_at(image, wanted: int) -> str | None:
    """Resolve one PE32+ IAT slot through bounded import descriptors/thunks."""
    pe = struct.unpack_from('<I', image.buf, 0x3c)[0]
    directory, size = struct.unpack_from('<II', image.buf, pe + 24 + 120)
    if not directory or not 20 <= size <= 1 << 20:
        raise ValueError('externalPackageImport: invalid import directory')
    read = lambda at, count: image.bytes_at_va(image.image_base + at, count)
    for index in range(min(size // 20, 256)):
        original, _, _, _, first = struct.unpack('<IIIII', read(directory + index * 20, 20))
        if not original and not first:
            return None
        if first <= wanted < first + 4096 * 8 and (wanted - first) % 8 == 0:
            if not original:
                raise ValueError('externalPackageImport: original thunk table required')
            ordinal = (wanted - first) // 8
            for slot in range(ordinal + 1):
                entry = struct.unpack('<Q', read(original + slot * 8, 8))[0]
                if not entry:
                    break
                if slot == ordinal:
                    if entry & (1 << 63):
                        return None
                    raw = read(entry + 2, 260)
                    end = raw.find(b'\0')
                    if end < 0:
                        raise ValueError('externalPackageImport: unterminated symbol')
                    return raw[:end].decode('ascii')
    return None


def _b(value: int) -> str:
    """Signed disp8 operand."""
    if not -128 <= value < 128:
        raise ValueError('externalPackageOperand: disp8 out of range')
    return (value & 255).to_bytes(1, 'little').hex()


def _d(value: int) -> str:
    """DWORD immediate/disp32 operand."""
    return (value & 0xffffffff).to_bytes(4, 'little').hex()


def _ints(block, fields, label, fail, limit=1 << 16):
    if not isinstance(block, dict) or set(block) != set(fields) or any(
            type(block[f]) is not int or not 0 <= block[f] <= limit for f in fields):
        fail('externalPackageLayout', label, sorted(fields), block)
    return block


def _layout_instructions(contract: dict, fail) -> dict:
    """Each layout/status value bound to the operand bytes that read or write it."""
    ctx = _ints({k: v for k, v in contract.get('lookupContext', {}).items() if k != 'primaryContextRva'},
                ('ioContextOffset','lockOffset','tableOffset','loadedCountOffset','loadedTailOffset',
                 'loadedHeadOffset','observerRegisteredOffset'), 'lookupContext', fail, 4096)
    t = _ints(contract.get('lookupTable'), ('bankRowsOffset','bankCountOffset','soundRowsOffset','soundCountOffset',
              'externalRowsOffset','externalCountOffset','packagesOffset','packageCountOffset','dirtyOffset',
              'languageNamesOffset','languageNameCountOffset','currentLanguageOffset','languageNameRecordBytes',
              'languageNameIdOffset','packageIndexLimit','initialPackageCapacity'), 'lookupTable', fail, 65535)
    rows = contract.get('rowLayouts', {})
    row_fields = ('rowBytes','keyOffset','keyBytes','languageOffset','packageIndexOffset','blockBytesOffset',
                  'byteLengthOffset','startBlockOffset')
    n = _ints(rows.get('numeric'), row_fields, 'rowLayouts.numeric', fail, 64)
    x = _ints(rows.get('external'), row_fields, 'rowLayouts.external', fail, 64)
    rules = contract.get('searchRules', {})
    if {k: rules.get(k) for k in SEARCH_RULES} != SEARCH_RULES or rules.get('bankCodecs') != [0, 30, 31]:
        fail('externalPackageSearchRules', 'searchRules', SEARCH_RULES, rules)
    q = _ints(contract.get('requestLayout'), ('nameOffset','numericKeyOffset','flagsOffset','modeOffset',
              'callbackOffset','resultOffset','companyOffset','codecOffset'), 'requestLayout', fail, 127)
    d = _ints(contract.get('descriptorLayout'), ('byteLengthOffset','startBlockOffset','byteOffsetOffset',
              'keyLowOffset','encryptionOffset','packageOffset','blockBytesOffset'), 'descriptorLayout', fail, 127)
    p = contract.get('packageLayout', {})
    _ints({k: v for k, v in p.items() if not k.endswith('Magic')}, ('nextOffset','idOffset','backingOffset',
          'referenceOffset','encryptionOffset','initialReference'), 'packageLayout', fail, 127)
    # Operand widths fix the row geometry: DWORD numeric keys and REX.W QWORD
    # external keys at the row base; rows scaled by 5*4 and 3*8 bytes.
    if (n['rowBytes'], n['keyOffset'], n['keyBytes'], x['rowBytes'], x['keyOffset'], x['keyBytes']) != (20, 0, 4, 24, 0, 8):
        fail('externalPackageRowGeometry', 'rowLayouts', 'numeric 5x4 DWORD key, external 3x8 QWORD key', rows)
    if (t['soundRowsOffset'] - t['bankRowsOffset'], t['soundCountOffset'] - t['soundRowsOffset'],
            t['externalCountOffset'] - t['externalRowsOffset'], t['bankRowsOffset'], q['nameOffset'], q['companyOffset'],
            d['byteLengthOffset']) != (16, t['bankCountOffset'], t['bankCountOffset'], 0, 0, 0, 0):
        fail('externalPackageTableGeometry', 'lookupTable', 'three {rows, count} tables from offset 0, zero-offset name/company/length', t)
    io, lock = ctx['ioContextOffset'], ctx['lockOffset']
    lang_flag = rules['languageFlagOffset']
    bank_base, bank_last = rules['bankCodecs'][1], rules['bankCodecs'][2]
    e = {
        'defaultIoBatchDispatch': {'lockObject':'488d59'+_b(lock-io), 'loadPrimaryTable':'498b45'+_b(-io),
            'adjustPrimaryContext':'498d4d'+_b(-io), 'notFound':'83f8'+_b(rules['notFoundStatus']),
            'storeResult':'488947'+_b(q['resultOffset']), 'callbackSlot':'ff57'+_b(q['callbackOffset']),
            'retainRequests':'4d8bf0','retainIoContext':'4c8be9','loadRequest':'498b3e','passDescriptor':'488bd7'},
        'packageDescriptorLookup': {
            'requireReadMode':'837a'+_b(q['modeOffset'])+'00', 'loadFlags':'488b42'+_b(q['flagsOffset']),
            'loadCompany':'8b08', 'testNumericCompany':'85c9', 'loadCodec':'8b40'+_b(q['codecOffset']),
            'loadNumericKey':'8b52'+_b(q['numericKeyOffset']), 'bankCodecBase':'83c0'+_b(-bank_base),
            'bankCodecLastDelta':'83f8'+_b(bank_last-bank_base), 'loadName':'488b0b',
            'passNumericFlags':'4c8b43'+_b(q['flagsOffset']), 'passExternalFlags':'4c8b43'+_b(q['flagsOffset']),
            'numericTable':'488d8f'+_d(ctx['tableOffset']), 'numericPackageTable':'488d8f'+_d(ctx['tableOffset']),
            'externalTable':'488d8f'+_d(ctx['tableOffset']), 'externalPackageTable':'488d8f'+_d(ctx['tableOffset']),
            'numericPackageIndex':'0fb750'+_b(n['packageIndexOffset']),
            'externalPackageIndex':'0fb750'+_b(x['packageIndexOffset']),
            'numericBacking':'488b48'+_b(p['backingOffset']), 'externalBacking':'488b48'+_b(p['backingOffset']),
            'allocationFailure':'b8'+_d(rules['allocationFailureStatus']), 'fileNotFound':'b8'+_d(rules['notFoundStatus']),
            'numericLength':'8b43'+_b(n['byteLengthOffset']), 'externalLength':'8b43'+_b(x['byteLengthOffset']),
            'storeLength':'488901',
            'externalStoreLength':'488901',
            'numericStartBlock':'8b4b'+_b(n['startBlockOffset']), 'externalStartBlock':'8b4b'+_b(x['startBlockOffset']),
            'storeStartBlock':'488948'+_b(d['startBlockOffset']), 'externalStoreStartBlock':'488948'+_b(d['startBlockOffset']),
            'numericBlockBytes':'8b43'+_b(n['blockBytesOffset']), 'externalBlockBytes':'8b43'+_b(x['blockBytesOffset']),
            'storeBlockBytes':'8941'+_b(d['blockBytesOffset']), 'externalStoreBlockBytes':'8941'+_b(d['blockBytesOffset']),
            'storePackage':'488968'+_b(d['packageOffset']), 'externalStorePackage':'488968'+_b(d['packageOffset']),
            'loadEncryption':'0fb645'+_b(p['encryptionOffset']), 'externalLoadEncryption':'0fb645'+_b(p['encryptionOffset']),
            'storeEncryption':'8841'+_b(d['encryptionOffset']), 'externalStoreEncryption':'8841'+_b(d['encryptionOffset']),
            'numericByteOffsetStartBlock':'8b4b'+_b(n['startBlockOffset']),
            'numericByteOffsetBlockBytes':'0faf4b'+_b(n['blockBytesOffset']),
            'externalByteOffsetBlockBytes':'8b4b'+_b(x['blockBytesOffset']),
            'externalByteOffsetStartBlock':'0faf4b'+_b(x['startBlockOffset']),
            'storeByteOffset':'8948'+_b(d['byteOffsetOffset']), 'loadKeyLow':'8b03', 'storeKeyLow':'8941'+_b(d['keyLowOffset']),
            'retainPackageReference':'ff45'+_b(p['referenceOffset']),
            'requireExternalCompany':'83f9'+_b(rules['externalCompany']), 'loadExternalName':'488b0a'},
        'numericRowLookup': {'testLanguageFlag':'418078'+_b(lang_flag)+'00',
            'loadCurrentLanguage':'440fb741'+_b(t['currentLanguageOffset']), 'neutralLanguage':'4533c0',
            'loadCodec':'8b40'+_b(q['codecOffset']), 'testCodec':'85c0', 'bankCodecBase':'83c0'+_b(-bank_base),
            'bankCodecLastDelta':'83f8'+_b(bank_last-bank_base), 'selectSoundTable':'4883c1'+_b(t['soundRowsOffset'])},
        'externalRowSearch': {'requireExternalCompany':'418338'+_b(rules['externalCompany']),
            'testLanguageFlag':'453848'+_b(lang_flag), 'loadCurrentLanguage':'440fb759'+_b(t['currentLanguageOffset']),
            'loadRows':'488b71'+_b(t['externalRowsOffset']), 'loadCount':'8b79'+_b(t['externalCountOffset']),
            'scaleMiddle':'4c8d0452', 'compareMiddleKey':'4a391cc6', 'scaleScan':'488d1440', 'compareScanKey':'48391cd6',
            'compareMiddleLanguage':'6646395cc6'+_b(x['languageOffset']), 'compareScanLanguage':'66453958'+_b(x['languageOffset']),
            'loadBestIndex':'410fb741'+_b(x['packageIndexOffset']), 'compareScanIndex':'66413940'+_b(x['packageIndexOffset']),
            'middleKeyBelow':'720f', 'middleLanguageBelow':'7205', 'keepBestUnlessGreater':'7603'},
        'numericRowSearch': {'loadRows':'488b31', 'loadCount':'8b59'+_b(t['bankCountOffset']),
            'scaleMiddle':'4c8d0492', 'compareMiddleKey':'46391c86', 'scaleScan':'488d1480', 'compareScanKey':'44391c96',
            'compareMiddleLanguage':'6642397c86'+_b(n['languageOffset']), 'compareScanLanguage':'66413978'+_b(n['languageOffset']),
            'loadBestIndex':'410fb741'+_b(n['packageIndexOffset']), 'compareScanIndex':'66413940'+_b(n['packageIndexOffset']),
            'middleKeyBelow':'720f', 'middleLanguageBelow':'7205', 'keepBestUnlessGreater':'7603'},
        'numericRowOrder': {'loadKey':'448b09', 'compareKey':'443b0a', 'loadLanguage':'0fb749'+_b(n['languageOffset']),
            'compareLanguage':'663b4a'+_b(n['languageOffset']), 'greater':'b801000000', 'less':'41b8ffffffff',
            'selectLess':'410f42c0', 'equal':'33c0'},
        'externalRowOrder': {'loadKey':'4c8b09', 'compareKey':'4c3b0a', 'loadLanguage':'0fb749'+_b(x['languageOffset']),
            'compareLanguage':'663b4a'+_b(x['languageOffset']), 'greater':'b801000000', 'less':'41b8ffffffff',
            'selectLess':'410f42c0', 'equal':'33c0'},
        'packageByIndex': {'compareCount':'3b41'+_b(t['packageCountOffset']), 'loadPackages':'488b41'+_b(t['packagesOffset']),
            'rejectBeyondCount':'730c', 'loadPackage':'488b04d0'},
        'packageSlotRelease': {'compareCount':'3b41'+_b(t['packageCountOffset']), 'loadPackages':'488b41'+_b(t['packagesOffset']),
            'clearPackage':'48c704d000000000', 'markDirty':'c641'+_b(t['dirtyOffset'])+'01'},
        'packageIndexOf': {'loadCount':'448b41'+_b(t['packageCountOffset']), 'loadPackages':'4c8b49'+_b(t['packagesOffset']),
            'notFound':'b8'+_d(t['packageIndexLimit']), 'comparePackage':'493914c1'},
        'packageIndexAllocation': {'indexLimit':'41be'+_d(t['packageIndexLimit']), 'compareLimit':'413bc6',
            'initialCapacity':'bf'+_d(t['initialPackageCapacity']), 'doubleCapacity':'03ff',
            'loadPackages':'488b4b'+_b(t['packagesOffset']), 'appendPackage':'48892cd1',
            'countPackage':'ff43'+_b(t['packageCountOffset'])},
        'packageTableMerge': {'testDirty':'403879'+_b(t['dirtyOffset']), 'clearDirty':'40887b'+_b(t['dirtyOffset']),
            'restampBank':'668908', 'remapLiveSlot':'66410f45c0', 'nextLiveIndex':'66410f44c0',
            'soundRows':'488d4b'+_b(t['soundRowsOffset']), 'externalRows':'488d4b'+_b(t['externalRowsOffset']),
            'replaceBank':'488903', 'replaceSound':'488943'+_b(t['soundRowsOffset']),
            'replaceExternal':'488943'+_b(t['externalRowsOffset']), 'storeCompactCount':'8943'+_b(t['packageCountOffset'])},
        'numericRowMerge': {'compareKey':'443909', 'existingKeyAbove':'0f97c0', 'existingLanguageNotBelow':'0f93c0',
            'compareLanguage':'663941'+_b(n['languageOffset']), 'loadExistingIndex':'0fb742'+_b(n['packageIndexOffset']),
            'storeExistingIndex':'66894a'+_b(n['packageIndexOffset']), 'allocationFailure':'b8'+_d(rules['allocationFailureStatus'])},
        'externalRowMerge': {'compareKey':'4c3909', 'existingKeyAbove':'0f97c0', 'existingLanguageNotBelow':'0f93c0',
            'compareLanguage':'663941'+_b(x['languageOffset']), 'loadExistingIndex':'0fb742'+_b(x['packageIndexOffset']),
            'storeExistingIndex':'66894a'+_b(x['packageIndexOffset'])},
        'packageAdmission': {'observerRegistered':'4538af'+_d(ctx['observerRegisteredOffset']),
            'markObserverRegistered':'41c687'+_d(ctx['observerRegisteredOffset'])+'01',
            'lockObject':'498d47'+_b(lock), 'languageTable':'498d8f'+_d(ctx['tableOffset']),
            'lookupTable':'498db7'+_d(ctx['tableOffset']),
            'numericRowBytes':'41b8'+_d(n['rowBytes']), 'externalRowBytes':'41b8'+_d(x['rowBytes']),
            'bankIndexField':'488d42'+_b(n['packageIndexOffset']), 'soundIndexField':'488d47'+_b(n['packageIndexOffset']),
            'externalIndexField':'498d45'+_b(x['packageIndexOffset']),
            'loadHead':'498b47'+_b(ctx['loadedHeadOffset']), 'emptyHead':'4d8967'+_b(ctx['loadedHeadOffset']),
            'storeHead':'4d8967'+_b(ctx['loadedHeadOffset']), 'emptyTail':'4d8967'+_b(ctx['loadedTailOffset']),
            'linkNext':'49894424'+_b(p['nextOffset']), 'countPackage':'41ff47'+_b(ctx['loadedCountOffset']),
            'loadPackageId':'418b4424'+_b(p['idOffset'])},
        'packageRemoval': {'loadHead':'498b7d'+_b(ctx['loadedHeadOffset']), 'compareId':'3977'+_b(p['idOffset']),
            'loadNext':'488b7f'+_b(p['nextOffset']), 'notFound':'b8'+_d(rules['removalNotFoundStatus']),
            'lookupTable':'498d8d'+_d(ctx['tableOffset']), 'uncountPackage':'41ff4d'+_b(ctx['loadedCountOffset']),
            'releaseReference':'418346'+_b(p['referenceOffset'])+'ff'},
        'packageRowPurge': {'soundRows':'488d4b'+_b(t['soundRowsOffset']), 'loadExternalRows':'488b53'+_b(t['externalRowsOffset']),
            'loadExternalCount':'8b6b'+_b(t['externalCountOffset']), 'externalIndexField':'4c8d42'+_b(x['packageIndexOffset']),
            'compareKeptIndex':'663974c8'+_b(x['packageIndexOffset']), 'externalRowStride':'4d8d40'+_b(x['rowBytes']),
            'storeExternalRows':'4c8973'+_b(t['externalRowsOffset']), 'storeExternalCount':'896b'+_b(t['externalCountOffset'])},
        'packageHeaderLoad': {'packageMagic':'3d'+_d(int(p['packageMagic'],16)), 'encryptedMagic':'3d'+_d(int(p['encryptedMagic'],16)),
            'initialReference':'c743'+_b(p['referenceOffset'])+_d(p['initialReference']),
            'storePackageId':'8943'+_b(p['idOffset']), 'storeEncryption':'44886b'+_b(p['encryptionOffset']),
            'storeBacking':'488943'+_b(p['backingOffset'])},
        'packageLanguageMap': {'loadRegisteredCount':'8b41'+_b(t['languageNameCountOffset']), 'asciiUpperBound':'6683f919',
            'asciiLowerOffset':'6683c220'},
        'currentLanguageSelection': {'resetLanguage':'668979'+_b(t['currentLanguageOffset']),
            'storeLanguage':'668945'+_b(t['currentLanguageOffset']), 'testNames':'483979'+_b(t['languageNamesOffset']),
            'loadNames':'4c8b5d'+_b(t['languageNamesOffset']), 'loadNameCount':'448b55'+_b(t['languageNameCountOffset']),
            'nameRecordBytes':'4c69c8'+_d(t['languageNameRecordBytes']),
            'loadLanguageId':'410fb781'+_d(t['languageNameIdOffset'])},
        'currentLanguageCommand': {'lockObject':'488d4a'+_b(lock), 'unlockObject':'488d4f'+_b(lock),
            'lookupTable':'488d8f'+_d(ctx['tableOffset'])},
    }
    return e


def _rel32_target(row: dict, prefix: bytes) -> int | None:
    raw = bytes.fromhex(row['instructionHex'])
    if len(raw) != len(prefix) + 4 or not raw.startswith(prefix):
        return None
    return int(row['rva'], 16) + len(raw) + struct.unpack_from('<i', raw, len(prefix))[0]


def _rip_target(row: dict) -> int | None:
    """lea/mov reg,[rip+disp32] or mov [rip+disp32],reg with disp32 last."""
    raw = bytes.fromhex(row['instructionHex'])
    if len(raw) != 7 or raw[0] not in (0x48, 0x4c) or raw[1] not in (0x8d, 0x89, 0x8b) or raw[2] & 0xc7 != 0x05:
        return None
    return int(row['rva'], 16) + 7 + struct.unpack_from('<i', raw, 3)[0]


def _inside_pdata(records: dict, rva: int) -> bool:
    return any(start < rva < end for start, end, _ in records.values())


def validate_package_bytes(contract: dict, image, bodies: dict, records: dict, parent: dict) -> None:
    fail = preparation._fail
    if contract.get('schema') != SCHEMA or contract.get('status') != 'reviewedCurrentBuild':
        fail('externalPackageSchema', 'contract', SCHEMA, contract.get('schema'))
    if contract['nativeInputs'] != parent['nativeInputs']:
        fail('externalPackageInputs', 'selected inputs', parent['nativeInputs'], contract['nativeInputs'])
    groups = contract['nativeGroups']
    if len(groups) != len(GROUPS) or {g['key'] for g in groups} != GROUPS:
        fail('externalPackageGroups', 'groups', sorted(GROUPS), [g['key'] for g in groups])
    validate_native_group_declarations(groups)
    validate_native_group_windows(groups, image, bodies, records)
    witnesses = {g['key']: carrier._witnesses(g) for g in groups}
    entries = {g['key']: int(g['entryRva'], 16) for g in groups}
    for owner, values in _layout_instructions(contract, fail).items():
        for role, raw in values.items():
            actual = witnesses[owner][role]['instructionHex']
            if actual != raw:
                fail('externalPackageInstruction', owner+'.'+role, raw, actual)
    rules = contract['hashRules']
    if {k: rules.get(k) for k in ('encoding','caseFold','algorithm','stripExtension','normalizeSeparators','pathArgument')} != \
            {'encoding':'utf8','caseFold':'ascii-A-Z-only','algorithm':'fnv1-64','stripExtension':False,'normalizeSeparators':False,'pathArgument':0}:
        fail('externalPackageHashRules', 'algorithm', 'UTF-16 path at arg 0 / UTF-8 / ASCII folding / FNV-1', rules)
    hashed = {'retainText':'488bf1', 'utf8CodePage':'b9e9fd0000', 'asciiUpperBound':'3c19', 'asciiLowerOffset':'80c120',
              'seed':'48b8'+int(rules['seed'],0).to_bytes(8,'little').hex(),
              'multiplier':'49b8'+int(rules['multiplier'],0).to_bytes(8,'little').hex(),
              'multiply':'490fafc0', 'xorByte':'4833c1'}
    for role, raw in hashed.items():
        if witnesses['externalPathHash'][role]['instructionHex'] != raw:
            fail('externalPackageInstruction', 'externalPathHash.'+role, raw, witnesses['externalPathHash'][role]['instructionHex'])
    # Direct and tail calls: the rel32 operand must reach the declared entry.
    claims = {'unclaimedBody', 'ownedBy'}
    for edge in contract['callEdges']:
        row = witnesses[edge['group']][edge['role']]
        target = edge['target']
        if isinstance(target, str):
            wanted = entries[target]
        elif isinstance(target, dict) and target.get('claim') in claims:
            wanted = int(target['entryRva'], 16)
            if target['claim'] == 'ownedBy' and (target.get('ownerContract'), target.get('ownerGroup')) != ('wwise_package_transform_native', 'alignedPackageTransform'):
                fail('externalPackageCallOwner', edge['role'], 'aligned transform owner', target)
            if wanted not in records and _inside_pdata(records, wanted):
                fail('externalPackageCallEntry', edge['role'], 'function start', hex(wanted))
        else:
            fail('externalPackageCallTarget', edge['role'], 'group key or claimed body', target)
        actual = _rel32_target(row, b'\xe8') if row['instructionHex'].startswith('e8') else _rel32_target(row, b'\xe9')
        if actual != wanted:
            fail('externalPackageCall', edge['group']+'.'+edge['role'], hex(wanted), None if actual is None else hex(actual))
    imports = contract['imports']
    for call in contract['importCalls']:
        row = witnesses[call['group']][call['role']]
        slot = _rel32_target(row, b'\xff\x15') if row['instructionHex'].startswith('ff15') else _rel32_target(row, b'\x48\xff\x25')
        if slot is None or slot != int(imports[call['import']], 16) or _import_at(image, slot) != call['import']:
            fail('externalPackageImportCall', call['group']+'.'+call['role'], call['import'], row['instructionHex'])
    covered = {(c['group'], c['role']) for c in contract['importCalls']}
    for owner in ('defaultIoBatchDispatch', 'packageAdmission'):
        if not {(owner, 'enterLock'), (owner, 'leaveLock')} <= covered:
            fail('externalPackageLockCoverage', owner, 'enter and leave lock imports', sorted(covered))
    ctx = contract['lookupContext']
    base = int(ctx['primaryContextRva'], 16)
    io = contract['ioDispatch']
    named = {'primaryContext': base, 'ioContext': base + ctx['ioContextOffset'], 'lookupTable': base + ctx['tableOffset'],
             'primaryAddressPoint': int(io['primaryAddressPointRva'], 16), 'ioAddressPoint': int(io['ioAddressPointRva'], 16),
             'fileIdFormat': int(contract['fileIdFormat']['rva'], 16)}
    for binding in contract['addressBindings']:
        row = witnesses[binding['group']][binding['role']]
        wanted = named.get(binding['target'], entries.get(binding['target']))
        if wanted is None or _rip_target(row) != wanted:
            fail('externalPackageAddress', binding['group']+'.'+binding['role'], binding['target'], row['instructionHex'])
    required = {('defaultIoInitialization', r) for r in ('primaryContext','primaryAddressPoint','storePrimaryAddressPoint',
                'ioAddressPoint','storeIoAddressPoint','lookupTable')}
    if not required <= {(b['group'], b['role']) for b in contract['addressBindings']}:
        fail('externalPackageAddressCoverage', 'defaultIoInitialization', sorted(required), contract['addressBindings'])
    text = contract['fileIdFormat']['text']
    wide = (text + '\0').encode('utf-16-le')
    if image.bytes_at_va(image.image_base + named['fileIdFormat'], len(wide)) != wide:
        fail('externalPackageFileIdFormat', 'fileIdFormat', text, 'different UTF-16 text')
    slots = io['slots']
    expected = {('primaryAddressPointRva','packageAdmission'), ('primaryAddressPointRva','packageRemoval'),
                ('primaryAddressPointRva','packageDescriptorLookup'), ('ioAddressPointRva','defaultIoBatchDispatch')}
    if len(slots) != 4 or {(s['addressPoint'], s['targetOwner']) for s in slots} != expected:
        fail('externalPackageIoSlotCoverage', 'slots', sorted(expected), slots)
    for slot in slots:
        at = slot['offset']
        if type(at) is not int or not 0 <= at < 128 or at % 8:
            fail('externalPackageIoSlotOffset', slot['targetOwner'], 'bounded QWORD slot', at)
        raw = image.bytes_at_va(image.image_base + int(io[slot['addressPoint']], 16) + at, 8)
        target = image.image_base + entries[slot['targetOwner']]
        if len(raw) != 8 or struct.unpack('<Q', raw)[0] != target:
            fail('externalPackageIoSlotTarget', slot['targetOwner'], hex(target), raw.hex())
        if slot['targetOwner'] == 'packageDescriptorLookup' and witnesses['defaultIoBatchDispatch']['lookupSlot']['instructionHex'] != 'ff50'+_b(at):
            fail('externalPackageIoLookupSlot', 'dispatch', at, witnesses['defaultIoBatchDispatch']['lookupSlot']['instructionHex'])


def observer_spec(contract: dict) -> dict:
    """Pure projection; consumers must first admit the selected native gate."""
    groups = {g['key']:g for g in contract['nativeGroups']}
    witnesses = carrier._witnesses(groups['packageDescriptorLookup'])
    callers = {}
    for kind, role in (('anonymousExternalPackagePathHash','externalPathHash'),
                       ('anonymousExternalPackageKeyLookup','externalRowSearch')):
        row = witnesses[role]
        callers[kind] = {int(row['rva'],16)+len(bytes.fromhex(row['instructionHex'])):'packageDescriptorLookup'}
    table = contract['lookupTable']
    return {'callers':callers, 'ioAddressPointRva':contract['ioDispatch']['ioAddressPointRva'],
            'requiredKind':contract['searchRules']['externalCompany'],
            'externalRowsOffset':table['externalRowsOffset'], 'externalCountOffset':table['externalCountOffset']}


def external_path_key(path: str, contract: dict) -> int:
    """Compute the reviewed route's key; caller must admit the native contract."""
    if not isinstance(path,str) or not path or '\0' in path:
        raise ValueError('external package path must be nonempty terminated-text content')
    rules = contract['hashRules']
    if rules['algorithm'] != 'fnv1-64' or rules['encoding'] != 'utf8' or rules['caseFold'] != 'ascii-A-Z-only' or rules['stripExtension'] or rules['normalizeSeparators']:
        raise ValueError('unsupported external package hash rules')
    result, multiplier = int(rules['seed'],0), int(rules['multiplier'],0)
    for byte in path.encode('utf-8'):
        if 65 <= byte <= 90:
            byte += 32
        result = ((result * multiplier) & ((1 << 64)-1)) ^ byte
    return result
