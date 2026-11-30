"""Exact broadcast-Single Vector3 defaults in reachable constructor leaves.

This owns a current nominal field and its initialization bits. It does not
infer serialized width, execute the constructor, or claim physical extent.
"""
import hashlib

from scripts.game_data.il2cpp.formatter_value_paths import BytesPath


LABEL = 'generatedVectorDefaultSource'
TYPE = 'UnityEngine.Vector3'


def need(key, condition, detail=None):
    if not condition:
        raise ValueError(LABEL + '.' + key + ':' + str(detail)[:700])


def leaf_program(data, entry):
    """Own the call-free RCX field store, with every Single bit unchanged."""
    need('bounded-current-leaf', type(data) is bytes and 0 < len(data) <= 128 and type(entry) is int)
    g = BytesPath([(entry, data)], entry)
    site = g.at
    constant = g.relative('f30f1015')
    g.take('0f28c2', '0f14c2', 'f20f1141')
    offset = int.from_bytes(g.read(1), 'little', signed=True)
    g.take('f30f1151')
    last = int.from_bytes(g.read(1), 'little', signed=True)
    need('same-owned-contiguous-three-lanes', 16 <= offset <= 119 and last == offset + 8, (offset, last))
    g.take('c3')
    return dict(selectedBytes=g.seen, programBytes=g.at-entry,
                constantInstructionVa=site, constantAddress=constant,
                fieldOffset=offset, managedFieldBytes=12,
                sourceSingleLanes=[0, 0, 0], storedFieldSlices=[[0, 8], [8, 4]],
                everySingleBitPreserved=True, callFree=True, normalReturn=True,
                sameReceiverRcx=True, stackUnchanged=True,
                integerRegistersPreserved=['rcx', 'rdx', 'r8', 'r9', 'rbx', 'rbp', 'rsi', 'rdi', 'r12', 'r13', 'r14', 'r15'],
                volatileVectorWrites=['xmm0', 'xmm2'], physicalFunctionExtentProved=False)


def value_program(data, entry):
    """The current hidden Vector3 helper, preserving allocated RDX/R9."""
    need('bounded-current-value-helper', type(data) is bytes and 0 < len(data) <= 128 and type(entry) is int)
    g = BytesPath([(entry, data)], entry)
    constant = g.relative('f30f1015')
    g.take('0f28c2', '0f14c2', 'f20f1101', 'f30f115108', '488bc1', 'c3')
    return dict(selectedBytes=g.seen, programBytes=g.at-entry, constantAddress=constant,
                managedOutputBytes=12, hiddenOutputRegister='rcx', sameOutputReturnedInRax=True,
                storedOutputSlices=[[0, 8], [8, 4]], sourceSingleLanes=[0, 0, 0],
                everySingleBitPreserved=True, callFree=True, normalReturn=True,
                stackUnchanged=True, allocatedRdxPreserved=True, allocatedR9Preserved=True,
                allNonvolatileRegistersUnchanged=True, physicalFunctionExtentProved=False)


def constructor_program_current(regions, entry, barrier, *, base_slot, cache_slot, base_ctor):
    """Current codegen: RBX wrapper receiver, inline broadcast-Single Vector3
    default, two barriered holder stores (RAX and R9) and two inline same-class
    assignability predicates."""
    from scripts.game_data.memorypack import generated_lifecycle_sources as lifecycle
    need('independent-base-constructor-and-holder-domain', type(base_ctor) is int and base_ctor > 0
         and 16 <= base_slot < cache_slot < 128)
    b, c = bytes((base_slot,)).hex(), bytes((cache_slot,)).hex()
    g = BytesPath(regions, entry)
    g.take('4053', '4883ec20')
    flag = lifecycle._direct_flag(g, '803d')
    g.take('488bd9')
    lifecycle._initialized(g)
    site = g.at
    ancestor = dict(site=site, cell=g.relative('488b0d'))
    g.take('83b9e000000000')
    lifecycle._initialized(g)
    g.take('33d2', '488bcb')
    g.call(base_ctor)
    site = g.at
    allocation = dict(site=site, cell=g.relative('488b0d'))
    allocator = g.relative('e8')
    g.take('4c8bc8', '4885c0')
    lifecycle._nonnull(g)
    constant = g.relative('f30f1015')
    g.take('4889742430', '48897c2438', '0f28c2', '488d4b'+c, '0f14c2', 'f20f1140')
    field = int.from_bytes(g.read(1), 'little', signed=True)
    g.take('f30f1150')
    last = int.from_bytes(g.read(1), 'little', signed=True)
    need('same-Original-three-lane-field', 16 <= field <= 119 and last == field+8)
    g.take('488943'+c)
    g.call(barrier)
    g.take('488d4b'+b, '4c894b'+b)
    g.call(barrier)
    g.take('488b7b'+b)
    usages, predicates, calls = [], [], []
    site = g.at
    usages.append(dict(site=site, cell=g.relative('488b35')))
    g.take('4885ff')
    lifecycle._nonnull(g)
    for index in range(2):
        if index:
            site = g.at
            usages.append(dict(site=site, cell=g.relative('488b35')))
        g.take('488b0f', '488bd6')
        calls.append(g.at)
        predicates.append(g.relative('e8'))
        g.take('84c0')
        lifecycle._nonnull(g)
        if not index:
            g.take('48897b'+c)
    need('same-current-allocation-and-both-predicates', len(set(predicates)) == 1 and all(u['cell'] == allocation['cell'] for u in usages))
    g.take('488d4b'+c, '488b742430', '488b7c2438', '4883c420', '5b')
    need('same-restored-tail-barrier', g.relative('e9') == barrier)
    return dict(selectedBytes=g.seen, initializedFlag=flag, constructor=True,
                allocation=allocation, allocationTarget=allocator, baseClassUsage=ancestor, baseReady=None,
                baseConstructorTarget=base_ctor, instanceSetter=None,
                inlineHolderWrites=[dict(offset=o,bytes=8,sameAllocatedReference=True) for o in (cache_slot,base_slot)],
                strictCast=None,
                inlineStrictCasts=dict(predicateTarget=predicates[0], predicateCalls=calls,
                    sameBaseReferenceCached=True, successfulPredicateConditional=True,
                    runtimePredicateOutcomeObserved=False, referenceRegister='rdi', classRegister='rsi',
                    entryRspRestored=True, nonvolatilesRestored=['rbx', 'rsi', 'rdi']),
                classUsages=usages, baseHolderOffset=base_slot, typedCacheOffset=cache_slot,
                originalConstructorCalled=False, originalConstructorTarget=None,
                originalConstructorEffectsProved=False, disabledBarrierPreservesR9Required=True,
                normalReturnViaBarrier=True,
                vectorDefaultInitialization=dict(mode='inline-broadcast-Single', constantAddress=constant,
                    fieldOffset=field, bytes=12, storedSlices=[[0,8],[8,4]], everySingleBitPreserved=True),
                entryRspRestored=True, nonvolatileRegistersRestored=['rbx','rsi','rdi'])


def constructor_program(regions, entry, barrier, *, base_slot, cache_slot, base_ctor):
    """Typed allocation, inline Vector3 defaults, two whole holders and tail."""
    from scripts.game_data.memorypack import generated_lifecycle_sources as lifecycle
    need('independent-base-constructor-and-holder-domain', type(base_ctor) is int and base_ctor > 0
         and 16 <= base_slot < cache_slot < 128)
    b, c = bytes((base_slot,)).hex(), bytes((cache_slot,)).hex()
    g = BytesPath(regions, entry)
    if bytes(g.bytes.get(entry+i, 0) for i in range(2)) == b'\x40\x53':
        return constructor_program_current(regions, entry, barrier, base_slot=base_slot, cache_slot=cache_slot, base_ctor=base_ctor)
    g.take('4057', '4883ec20')
    flag = lifecycle._direct_flag(g, '803d')
    g.take('488bf9')
    lifecycle._initialized(g)
    site = g.at
    ancestor = dict(site=site, cell=g.relative('488b0d'))
    g.take('83b9e000000000')
    lifecycle._initialized(g)
    g.take('33d2', '488bcf')
    g.call(base_ctor)
    site = g.at
    allocation = dict(site=site, cell=g.relative('488b0d'))
    allocator = g.relative('e8')
    g.take('4c8bc8', '4885c0')
    lifecycle._nonnull(g)
    constant = g.relative('f30f1015')
    g.take('48895c2430', '0f28c2', '488d4f'+c, '0f14c2', 'f20f1140')
    field = int.from_bytes(g.read(1), 'little', signed=True)
    g.take('f30f1150')
    last = int.from_bytes(g.read(1), 'little', signed=True)
    need('same-Original-three-lane-field', 16 <= field <= 119 and last == field+8)
    g.take('488947'+c)
    g.call(barrier)
    g.take('488d4f'+b, '4c894f'+b)
    g.call(barrier)
    g.take('488b5f'+b)
    usages, casts = [], []
    for index in range(2):
        at = g.at
        usages.append(dict(site=at, cell=g.relative('488b15')))
        if not index:
            g.take('488bcb')
        casts.append(g.relative('e8'))
        if not index:
            g.take('488947'+c, '488bcb')
    need('same-current-allocation-and-both-casts', len(set(casts)) == 1 and all(u['cell'] == allocation['cell'] for u in usages))
    g.take('488d4f'+c, '488b5c2430', '4883c420', '5f')
    need('same-restored-tail-barrier', g.relative('e9') == barrier)
    return dict(selectedBytes=g.seen, initializedFlag=flag, constructor=True,
                allocation=allocation, allocationTarget=allocator, baseClassUsage=ancestor, baseReady=None,
                baseConstructorTarget=base_ctor, instanceSetter=None,
                inlineHolderWrites=[dict(offset=o,bytes=8,sameAllocatedReference=True) for o in (cache_slot,base_slot)],
                strictCast=casts[0], classUsages=usages, baseHolderOffset=base_slot, typedCacheOffset=cache_slot,
                originalConstructorCalled=False, originalConstructorTarget=None,
                originalConstructorEffectsProved=False, normalReturnViaBarrier=True,
                vectorDefaultInitialization=dict(mode='inline-broadcast-Single', constantAddress=constant,
                    fieldOffset=field, bytes=12, storedSlices=[[0,8],[8,4]], everySingleBitPreserved=True),
                entryRspRestored=True, nonvolatileRegistersRestored=['rbx','rdi'])


def factory_program(regions, entry, barrier, *, base_slot, cache_slot):
    """Fresh typed Original, owned hidden helper, field copy and holder setter."""
    from scripts.game_data.memorypack import generated_lifecycle_sources as lifecycle
    need('finite-current-holder-domain', 16 <= base_slot < cache_slot < 128)
    b, c = bytes((base_slot,)).hex(), bytes((cache_slot,)).hex()
    g = BytesPath(regions, entry)
    g.take('48895c2408', '57', '4883ec30')
    flag = lifecycle._direct_flag(g,'803d')
    g.take('488bf9')
    lifecycle._initialized(g)
    site = g.at
    allocation = dict(site=site,cell=g.relative('488b0d'))
    allocator = g.relative('e8')
    g.take('488bd0','4885c0')
    lifecycle._nonnull(g)
    g.take('488d4c2420')
    helper_site = g.at
    helper = g.relative('e8')
    g.take('4533c0','8b4808','f20f1000','f20f1142')
    field = int.from_bytes(g.read(1),'little',signed=True)
    g.take('894a')
    last = int.from_bytes(g.read(1),'little',signed=True)
    need('same-helper-output-three-lane-field',16 <= field <= 119 and last == field+8)
    g.take('488bcf')
    setter = g.relative('e8')
    g.take('488b5f'+b)
    usages, casts = [], []
    for index in range(2):
        at = g.at
        usages.append(dict(site=at,cell=g.relative('488b15')))
        if not index:
            g.take('488bcb')
        casts.append(g.relative('e8'))
        if not index:
            g.take('488947'+c,'488bcb')
    need('factory-same-current-allocation-and-casts',len(set(casts)) == 1 and all(u['cell'] == allocation['cell'] for u in usages))
    g.take('488d4f'+c,'488b5c2440','4883c430','5f')
    need('factory-same-restored-tail-barrier',g.relative('e9') == barrier)
    return dict(selectedBytes=g.seen,initializedFlag=flag,constructor=False,allocation=allocation,allocationTarget=allocator,
                baseClassUsage=None,baseReady=None,instanceSetter=setter,inlineHolderWrites=None,
                strictCast=casts[0],classUsages=usages,baseHolderOffset=base_slot,typedCacheOffset=cache_slot,
                originalConstructorCalled=False,originalConstructorTarget=None,originalConstructorEffectsProved=False,
                normalReturnViaBarrier=True,entryRspRestored=True,nonvolatileRegistersRestored=['rbx','rdi'],
                vectorDefaultInitialization=dict(mode='owned-hidden-Vector3-helper',helperTarget=helper,
                    helperCallVa=helper_site,outputLocal=32,allocatedOriginalRegister='rdx',fieldOffset=field,
                    bytes=12,storedSlices=[[0,8],[8,4]],everySingleBitPreserved=True))


def _ancestry(ctx, name):
    owners = []
    while name not in ('', 'object', 'System.Object'):
        need('bounded-current-class-ancestry', name not in owners and len(owners) < 32)
        owners.append(name)
        name = ctx.parent(name)
    return owners


def derive_original(image, pins, *, original_type):
    """Freshly bind the complete leaf to its exact metadata-owned Vector3."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
    from scripts.game_data.memorypack import scalar_param_native as scalar
    from scripts.game_data.memorypack.generated_vector_member_sources import layout

    _publication_gate(image, pins)
    ctx = NativeReferenceContext(image)
    md, base = image.metadata, image.pe.image_base
    choices = image.named_type_definitions.get(original_type, ())
    need('one-current-original-definition', len(choices) == 1)
    owner = choices[0]
    need('current-nongeneric-reference-original', not ctx.is_value_type(original_type) and owner.generic_container_index < 0)
    methods = [m for m in md.methods_for(owner)
               if md.string(m.name_index) == '.ctor' and m.parameter_count == 0]
    need('one-metadata-owned-zero-argument-constructor', len(methods) == 1)
    method = methods[0]
    scalar.owned_method_abi(image, ctx, method.index, owner.index, ('void', 1, False), [], LABEL+'.constructor')
    need('nongeneric-constructor', method.generic_container_index < 0)
    entry = image.method_pointer_va(method)
    data = image.pe.bytes_at_va(entry, 128)
    mixed = data[8:10] == bytes.fromhex('c781')
    if mixed:
        from scripts.game_data.memorypack.generated_mixed_vector_default_sources import leaf_program as mixed_leaf
        program = mixed_leaf(data, entry)
    else:
        program = leaf_program(data, entry)
    fields = []
    scalar_fields = []
    for typename in _ancestry(ctx, original_type):
        for field in md.fields_for(ctx.index.types[typename]):
            if ctx.field_attributes(field.type_index) & 16:
                continue
            name = md.string(field.name_index)
            fact = ctx.field(typename+'::'+name)
            if fact[2] == program['fieldOffset']:
                need('exact-nominal-Vector3-field', fact[1] == TYPE, fact)
                scalar.ordinary(image, ctx.type_pointer(field.type_index), 17, LABEL+'.field')
                fields.append(fact)
            if mixed and fact[2] == program['scalarDefaultInitialization']['offset']:
                need('exact-owned-DWORD-scalar-field', fact[1] in ('int', 'uint'), fact)
                scalar.ordinary(image, ctx.type_pointer(field.type_index), 8 if fact[1] == 'int' else 9, LABEL+'.scalarField')
                scalar_fields.append(fact)
    need('one-current-owned-field', len(fields) == 1, fields)
    need('one-current-owned-scalar-default-field', not mixed or len(scalar_fields) == 1, scalar_fields)
    nominal = layout(image, ctx, TYPE)
    constant = image.pe.bytes_at_va(program['constantAddress'], 4)
    length = program['programBytes']
    _publication_gate(image, pins)
    result = dict(schema='endfield.generated-vector-default-source.v1', status='validated', nativeInputs=dict(pins),
                originalType=original_type, method=[method.index, original_type, '.ctor', entry-base],
                program=program, field=fields[0], layout=nominal,
                codeWindows=[dict(startRva=entry-base, endRva=entry-base+length,
                                  sha256=hashlib.sha256(data[:length]).hexdigest().upper())],
                constantData=dict(startRva=program['constantAddress']-base,
                                  endRva=program['constantAddress']-base+4,
                                  hex=constant.hex().upper(), sha256=hashlib.sha256(constant).hexdigest().upper()),
                storedFieldHex=constant.hex().upper()*3,
                completeReachableEntryProgramProved=True, physicalFunctionExtentProved=False,
                exclusiveMethodPointerOwnershipClaimed=False, constructorInvocationObserved=False,
                wireGrammarAdmitted=False, wrapperFactoryAdmitted=False,
                evidenceBoundary=dict(exact='Current metadata-owned constructor entry, exact inherited nominal Vector3 field/layout, RIP constant bytes and complete call-free three-Single initialization program.',
                    conditional='Valid writable current Original receiver and stable readable constant source; runtime execution is not observed.',
                    unresolved=['wrapper constructor and CreateInstance composition', 'physical function extent', 'serialized fields and grammar']))
    if mixed:
        result['scalarDefaultField'] = scalar_fields[0]
        result['scalarDefaultInitialization'] = program['scalarDefaultInitialization']
    return result


def derive_value_helper(image, pins, *, source_target):
    """Bind the actual named static getter to its independently parsed leaf."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
    from scripts.game_data.memorypack import scalar_param_native as scalar
    from scripts.game_data.memorypack.generated_vector_member_sources import layout
    _publication_gate(image,pins)
    ctx=NativeReferenceContext(image)
    md,base=image.metadata,image.pe.image_base
    td=ctx.index.types[TYPE]
    selected=[m for m in md.methods_for(td) if md.string(m.name_index)=='get_one'
              and image.method_pointer_va(m)==source_target]
    need('one-actual-owned-Vector3-helper',len(selected)==1)
    method=selected[0]
    need('static-nongeneric-noarg-value-helper',bool(method.flags&16) and method.generic_container_index<0
         and method.parameter_count==0 and not list(md.parameters_for(method)) and ctx.type_name(method.return_type)==TYPE)
    scalar.ordinary(image,ctx.type_pointer(method.return_type),17,LABEL+'.valueHelperReturn')
    nominal=layout(image,ctx,TYPE)
    data=image.pe.bytes_at_va(source_target,128)
    program=value_program(data,source_target)
    constant=image.pe.bytes_at_va(program['constantAddress'],4)
    _publication_gate(image,pins)
    return dict(method=[method.index,TYPE,'get_one',source_target-base],layout=nominal,program=program,
                codeWindows=[dict(startRva=source_target-base,endRva=source_target-base+program['programBytes'],
                                  sha256=hashlib.sha256(data[:program['programBytes']]).hexdigest().upper())],
                constantData=dict(startRva=program['constantAddress']-base,endRva=program['constantAddress']-base+4,
                                  hex=constant.hex().upper(),sha256=hashlib.sha256(constant).hexdigest().upper()),
                storedValueHex=constant.hex().upper()*3,physicalFunctionExtentProved=False,
                sourceInvocationObserved=False,wireGrammarAdmitted=False)


def bind_initialization(image,pins,original_type,program,barrier):
    """Re-prove current Original bits and the inline/helper source independently."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.memorypack.skill_passive_map_sources import _barrier
    _publication_gate(image,pins)
    original=derive_original(image,pins,original_type=original_type)
    record=program['vectorDefaultInitialization']
    need('same-independent-current-nominal-field',record['fieldOffset']==original['field'][2]
         and record['bytes']==original['layout']['managedBytes']==12
         and record['storedSlices']==[[0,8],[8,4]] and record['everySingleBitPreserved'] is True)
    helper=None
    if record['mode']=='inline-broadcast-Single':
        bits=image.pe.bytes_at_va(record['constantAddress'],4).hex().upper()*3
    else:
        need('finite-current-default-source',record['mode']=='owned-hidden-Vector3-helper')
        helper=derive_value_helper(image,pins,source_target=record['helperTarget'])
        need('helper-preserves-allocated-Original-RDX',helper['program']['allocatedRdxPreserved'] is True)
        bits=helper['storedValueHex']
    need('same-independent-constructor-default-bits',bits==original['storedFieldHex'])
    if 'scalarDefaultInitialization' in original:
        selected = program.get('scalarDefaultInitialization', {})
        expected = original['scalarDefaultInitialization']
        need('same-independent-owned-scalar-default',
             all(selected.get(key) == expected[key] for key in ('offset', 'bytes', 'constantHex'))
             and selected.get('bytes') == 4 and original['scalarDefaultField'][2] == selected.get('offset'))
    else:
        need('no-unowned-scalar-default', 'scalarDefaultInitialization' not in program)
    collector=_barrier(image,barrier)
    _publication_gate(image,pins)
    return dict(originalConstructor=original,valueHelper=helper,currentCollector=collector,
                identicalNominalDefaultBits=True,wrapperFactorySourceSelected=True,
                initializedSourceRuntimeOutcomeObserved=False,wireGrammarAdmitted=False)


def yz_vector_scalar_leaf_program(data, entry):
    """Zero-X plus two RIP-Single loads into a Vector3 field, followed by RCX scalar defaults."""
    from scripts.game_data.memorypack.generated_lifecycle_sources import original_leaf_program
    need('bounded-yz-leaf', type(data) is bytes and 32 < len(data) <= 128 and type(entry) is int)
    g = BytesPath([(entry, data)], entry)
    y_site = g.at; y_addr = g.relative('f30f100d')
    g.take('0f57c0')
    z_site = g.at; z_addr = g.relative('f30f1015')
    g.take('0f14c1', 'f20f1141')
    offset = int.from_bytes(g.read(1), 'little', signed=True)
    g.take('f30f1151')
    last = int.from_bytes(g.read(1), 'little', signed=True)
    need('contiguous-yz-vector3-lanes', 16 <= offset <= 119 and last == offset + 8, (offset, last))
    prefix_bytes = g.at - entry
    scalar_tail = original_leaf_program(data[prefix_bytes:], g.at)
    need('yz-leaf-direct-return', scalar_tail['normalReturn'] is True and scalar_tail.get('tailTargetVa') is None)
    vec_span = set(range(offset, offset + 12))
    for store in scalar_tail['stores']:
        need('disjoint-yz-vector-and-scalar-store',
             not (vec_span & set(range(store['offset'], store['offset'] + store['bytes']))), store)
    return dict(selectedBytes=g.seen + scalar_tail['selectedBytes'],
                programBytes=prefix_bytes + scalar_tail['programBytes'],
                yConstantInstructionVa=y_site, yConstantAddress=y_addr,
                zConstantInstructionVa=z_site, zConstantAddress=z_addr,
                fieldOffset=offset, managedFieldBytes=12,
                storedFieldSlices=[[0, 8], [8, 4]], xZeroed=True,
                scalarStores=scalar_tail['stores'], callFree=True, normalReturn=True,
                sameReceiverRcx=True, stackUnchanged=True,
                allNonvolatileRegistersUnchanged=True,
                volatileVectorWrites=['xmm0', 'xmm1', 'xmm2'], physicalFunctionExtentProved=False)


def derive_yz_vector_scalar_leaf(image, pins, *, original_type):
    """Freshly bind a zero-X/RIP-YZ Vector3 plus scalar-default constructor leaf."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
    from scripts.game_data.memorypack import scalar_param_native as scalar
    from scripts.game_data.memorypack.generated_vector_member_sources import layout
    _publication_gate(image, pins)
    ctx = NativeReferenceContext(image)
    md, base = image.metadata, image.pe.image_base
    choices = image.named_type_definitions.get(original_type, ())
    need('one-current-original-definition', len(choices) == 1)
    owner = choices[0]
    need('current-nongeneric-reference-original', not ctx.is_value_type(original_type) and owner.generic_container_index < 0)
    methods = [m for m in md.methods_for(owner) if md.string(m.name_index) == '.ctor' and m.parameter_count == 0]
    need('one-metadata-owned-zero-argument-constructor', len(methods) == 1)
    method = methods[0]
    scalar.owned_method_abi(image, ctx, method.index, owner.index, ('void', 1, False), [], LABEL+'.yzConstructor')
    need('nongeneric-constructor', method.generic_container_index < 0)
    entry = image.method_pointer_va(method)
    data = image.pe.bytes_at_va(entry, 128)
    program = yz_vector_scalar_leaf_program(data, entry)
    kinds = {'bool': (2, 1), 'byte': (5, 1), 'sbyte': (4, 1), 'short': (6, 2), 'ushort': (7, 2),
             'int': (8, 4), 'uint': (9, 4), 'long': (10, 8), 'ulong': (11, 8), 'float': (12, 4), 'double': (13, 8)}
    vec_fields = []
    scalar_fields = []
    for typename in _ancestry(ctx, original_type):
        for field in md.fields_for(ctx.index.types[typename]):
            if ctx.field_attributes(field.type_index) & 16:
                continue
            name = md.string(field.name_index)
            fact = ctx.field(typename+'::'+name)
            declared = ctx.type_name(field.type_index)
            if fact[2] == program['fieldOffset']:
                need('exact-nominal-Vector3-field', fact[1] == TYPE, fact)
                scalar.ordinary(image, ctx.type_pointer(field.type_index), 17, LABEL+'.yzField')
                vec_fields.append(fact)
            elif declared in kinds:
                scalar.ordinary(image, ctx.type_pointer(field.type_index), kinds[declared][0], LABEL+'.yzScalarField')
                scalar_fields.append(dict(owner=typename, name=name, typeName=declared, offset=fact[2], bytes=kinds[declared][1]))
    need('one-current-owned-yz-Vector3-field', len(vec_fields) == 1, vec_fields)
    joined_scalars = []
    for store in program['scalarStores']:
        owners = []
        for off in range(store['offset'], store['offset'] + store['bytes']):
            matches = [f for f in scalar_fields if f['offset'] <= off < f['offset'] + f['bytes']]
            need('yz-leaf-byte-owned-by-one-scalar-field', len(matches) == 1, (store, off, matches))
            if matches[0] not in owners:
                owners.append(matches[0])
        joined_scalars.append(dict(**store, fields=owners))
    nominal = layout(image, ctx, TYPE)
    need('aligned-yz-constants', program['yConstantAddress'] % 4 == 0 and program['zConstantAddress'] % 4 == 0)
    y_bytes = image.pe.bytes_at_va(program['yConstantAddress'], 4)
    z_bytes = image.pe.bytes_at_va(program['zConstantAddress'], 4)
    length = program['programBytes']
    _publication_gate(image, pins)
    return dict(schema='endfield.generated-yz-vector-scalar-leaf.v1', status='validated', nativeInputs=dict(pins),
                originalType=original_type, method=[method.index, original_type, '.ctor', entry-base],
                program=program, vectorField=vec_fields[0], layout=nominal,
                constantFieldStores=joined_scalars,
                codeWindows=[dict(startRva=entry-base, endRva=entry-base+length,
                                  sha256=hashlib.sha256(data[:length]).hexdigest().upper(),
                                  boundary='complete reachable call-free original-constructor entry program; physical extent unproved')],
                yConstantData=dict(startRva=program['yConstantAddress']-base, endRva=program['yConstantAddress']-base+4,
                                   hex=y_bytes.hex().upper()),
                zConstantData=dict(startRva=program['zConstantAddress']-base, endRva=program['zConstantAddress']-base+4,
                                   hex=z_bytes.hex().upper()),
                storedVectorHex='00000000' + y_bytes.hex().upper() + z_bytes.hex().upper(),
                completeReachableEntryProgramProved=True, physicalFunctionExtentProved=False,
                constructorInvocationObserved=False, wireGrammarAdmitted=False)
