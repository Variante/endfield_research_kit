"""Own WeightedSpIdle MC3/value12 canonical callback, positive list and parent join.

Every program is derived from the selected image. The 12-byte struct layout,
MC3/FF wrapper reader, hidden12 GetValue, canonical GenericMemoryPackFormatter
and closed ListFormatter<WeightedSpIdle> loop/capacity/Add/provider are proved
independently. Runtime callback selection and animation playback stay separate.
"""
import json
import struct

from scripts.game_data.il2cpp.formatter_value_paths import BytesPath
from scripts.game_data.memorypack.pooled_string_list_sources import flag

SCHEMA='endfield.animation-weighted-sp-idle-lists.v1'
TYPE='Beyond.Gameplay.View.Animation.WeightedSpIdle'
WRAPPER='Beyond.MemoryPack.Beyond_Gameplay_View_Animation_WeightedSpIdleForMemoryPack'
LIST='System.Collections.Generic.List`1<'+TYPE+'>'
PARENT='Beyond.Gameplay.View.Animation.SpecialIdleEntry'
FIELD_NAME='performSpIdles'
MEMBER_INDEX=3
WIRE='animation-extra-weighted-sp-idle-list'
CAPABILITY='animation-extra-value-list:'+TYPE
ELEMENT_CAPABILITY='animation-extra-record:'+TYPE
COUNT_LIMIT=4096
FIELDS=[['spIdleIndex','int',16],['weight','float',20],['groupId','int',24]]
WIRE_ORDER=[('groupId','int'),('spIdleIndex','int'),('weight','float')]


def need(check,condition,detail=None):
    if not condition:
        raise ValueError('animationWeightedSpIdleLists.'+check+(':'+str(detail)[:800]if detail is not None else''))


def norm(v):return json.loads(json.dumps(v))


def _calls(g):
    roles={}
    def call(role):
        site=g.at;target=g.relative('e8')
        need('same-call-role:'+role,role not in roles or roles[role]==target)
        roles[role]=target;return site
    return roles,call


def wrapper_program(regions,entry,*,new=False,null=False):
    need('literal-wrapper-path',type(new)is bool and type(null)is bool and not(new and null))
    g=BytesPath(regions,entry);s,call=_calls(g);allocation=None
    g.take('48895c2418','57','4883ec20');ready=flag(g)
    g.take('488bda','488bf9');g.branch('0f84',False)
    g.take('488d542430','c644243000','488bcf');call('header');g.take('84c0');g.branch('0f84',null)
    if null:
        g.take('488bcb','48c70300000000');call('barrier');g.take('90');g.jump('e9')
    else:
        g.take('4889742438','48833b00');g.branch('0f84',new)
        if new:
            allocation=dict(site=g.at,cell=g.relative('488b0d'));call('allocate')
            g.take('4885c0');g.branch('0f84',False)
            g.take('33c9','48894810','894818','488bcb','488903');call('barrier');g.take('90');g.jump('e9')
        g.take('0fb6742430','4080fe03');g.branch('0f85',False)
        g.take('488b33','488bcf');call('int32');g.take('4885f6');g.branch('74',False,1);g.take('894618')
        g.take('488bcf','488b33');call('int32');g.take('4885f6');g.branch('74',False,1);g.take('894610')
        g.take('488bcf','488b1b');call('single');g.take('4885db');g.branch('74',False,1)
        g.take('488b742438','f30f114314')
    g.take('488b5c2440','4883c420','5f','c3')
    return dict(selectedBytes=g.seen,symbols=s,metadataReadyFlag=ready,allocation=allocation,
        newWrapper=new,wrapperNull=null,memberCount=None if null else 3,
        wireOrder=[]if null else[n for n,_ in WIRE_ORDER],wireBytes=1 if null else 13,
        managedBytes=12,entryRspRestored=True,normalReturn=True)


def canonical_program(regions,entry,*,dispatch=False,canonical_target=None,null=False,create=True):
    need('literal-canonical-path',all(type(v)is bool for v in(dispatch,null,create)))
    g=BytesPath(regions,entry);s,call=_calls(g);type_site=None
    if dispatch:
        g.take('48895c2408','4889742410','48897c2418','4156','4883ec20','488b0a','4d8bf1','498bf0','488bda');call('prepare')
        g.take('488b3b');need('actual-compared-canonical',g.relative('488d0d')==canonical_target)
        g.take('488b8790010000','488bbf98010000','483bc1');g.branch('0f85',False)
        ready=flag(g);g.branch('0f84',False)
    else:
        g.take('4889742410','48897c2418','4156','4883ec20');ready=flag(g)
        g.take('498bf9','4d8bf0','488bf2');g.branch('0f84',False)
    g.take('488b4720','488bce','488b90c0000000','488b12');call('readNull');g.take('84c0');g.branch('0f85',null)
    if null:
        g.take('33c0','498906','41894608');g.jump('e9')
    else:
        if not dispatch:g.take('48895c2430')
        g.take('488b4720');type_site=g.at;g.relative('488b0d')
        g.take('488b98c0000000','83b9e000000000','488b5b50');g.branch('74',False,1)
        g.take('33d2','488bcb');call('typeHandle')
        if not dispatch:g.take('488b5c2430')
        g.take('4885c0');g.branch('74',False,1)
        g.take('33d2','488bc8');call('creationTest');g.take('84c0');g.branch('75',not create,1)
        if create:g.take('488b4720','488b88c0000000','488b4958');call('activate')
        else:g.take('33c0');g.jump('eb',1)
        g.take('488b4f20','4c8bc0','498bd6','4c8b89c0000000','488bce','4d8b4918');call('nonnull')
    if dispatch:g.take('488b5c2430')
    g.take('488b742438','488b7c2440','4883c420','415e','c3')
    return dict(selectedBytes=g.seen,symbols=s,metadataReadyFlag=ready,typeSite=type_site,dispatch=dispatch,
        null=null,create=None if null else create,managedBytes=12,defaultZeroBytes=12 if null else 0,
        entryRspRestored=True,normalReturn=True)


def list_program(regions,entry,*,count,new=True):
    need('literal-count-witness',type(count)is int and -1<=count<=3 and type(new)is bool and not(count==-1 and new))
    g=BytesPath(regions,entry);s,call=_calls(g);provider=None;callbacks=[];adds=[];backedge=None
    g.take('4053','55','4155','4156','4883ec48');ready=flag(g)
    g.take('498bd9','4d8bf0','4c8bea');g.branch('0f84',False)
    g.take('33c0','488d542478','33ed','4889442420','498bcd','896c2478','89442428');call('header')
    g.take('84c0');g.branch('0f84',count==-1)
    if count==-1:
        g.take('498bce','49892e');call('barrier');g.take('90');g.jump('e9')
    else:
        g.take('4c89a42488000000','4889742470','4889bc2480000000','4c897c2440','448b642478','49392e')
        g.branch('0f85',not new)
        if new:
            g.take('488b4b20','33d2','488b89c0000000');call('context')
            g.take('488bc8');call('allocate');g.take('488bf8','4885c0');g.branch('0f84',False)
            g.take('488b4b20','488b91c0000000','488b4a08','48396920');g.branch('0f84',False)
            g.take('488b4320','418bd4','488bcf','4c8b80c0000000','4d8b4008');call('constructor')
            g.take('498bce','49893e');call('barrier')
        else:
            g.take('488b4320','498b3e','488b88c0000000','488b4110','48396820')
            if g.bytes.get(g.at)==0x75:g.branch('75',True,1)
            else:g.branch('0f84',False)
            g.take('ff471c','896f18');g.jump('e9')
        provider=g.relative('488b0d');g.take('39a9e0000000');g.branch('0f84',False)
        g.take('488b4320','488b88c0000000','488b4918');call('provider')
        g.take('488bf8','4585e4');g.branch('0f8e',count==0)
        for index in range(max(count,0)):
            g.take('33c0','4889442420','89442428','4885ff');g.branch('0f84',False)
            g.take('4c8d4c2420','4d8bc5','488bd7');callbacks.append(call('dispatch'))
            g.take('498b36','f20f10442420','448b7c2428','f20f11442478','4885f6');g.branch('74',False,1)
            g.take('488b4320','488b88c0000000','488b4130','4883782000');g.branch('0f84',False)
            g.take('488b4320','488d542430','488bce','f20f11442430','44897c2438','4c8b80c0000000','4d8b4030')
            adds.append(call('Add'));g.take('ffc5','413bec');backedge=g.at;g.branch('0f8c',index+1<count)
        g.take('488b742470','488bbc2480000000','4c8b7c2440','4c8ba42488000000')
    g.take('4883c448','415e','415d','5d','5b','c3')
    return dict(selectedBytes=g.seen,symbols=s,metadataReadyFlag=ready,countWitness=count,newList=new,
        elementCallbackSites=callbacks,AddCallSites=adds,actualBackedgeVa=backedge if count>1 else None,
        providerClassCell=provider,headerBytes=4,managedElementBytes=12,elementWireBytes=None,
        callbackOutputZeroedBytes=12,sameComplete12CopiedToDistinctAddLocal=True,
        counter='EBP starts0/increments1',savedCount='R12D unchanged',
        normalReturn=True,entryRspRestored=True,allIntegerNonvolatilesRestored=True)


def require_capabilities(cap,element):
    need('own-MC3-value12-element',isinstance(element,dict)and element.get('typeName')==TYPE
        and element.get('wrapperName')==WRAPPER and element.get('memberCount')==3
        and element.get('orderedFieldNames')==[n for n,_ in WIRE_ORDER]
        and element.get('valueStorageKind')=='value12'and element.get('managedBytes')==12
        and element.get('referenceLaneOffsets')==element.get('paddingByteRanges')==[]
        and element.get('wholeGrammarAdmitted')is True and element.get('nullable')is True
        and element.get('nullMarker')==255 and element.get('nullWireBytes')==1
        and element.get('nullReturnsDefaultValue')is True and element.get('positiveWireBytes')==13
        and element.get('ordinaryOriginalCallbackAdmitted')is True
        and element.get('ordinaryOriginalReadValueAdmitted')is False
        and type(element.get('originalTypeDefinition'))is int and element['originalTypeDefinition']>=0
        and type(element.get('canonicalAdapterTargetRva'))is int and element['canonicalAdapterTargetRva']>0
        and type(element.get('formatterDeserializeMethodDefinition'))is int and element['formatterDeserializeMethodDefinition']>=0)
    need('own-value12-list-capability',isinstance(cap,dict)and cap.get('typeName')==LIST
        and cap.get('closedListType')==LIST and cap.get('elementType')==TYPE
        and cap.get('elementValueType')is True and cap.get('elementCapability')==ELEMENT_CAPABILITY
        and cap.get('managedElementBytes')==12 and cap.get('headerBytes')==4
        and cap.get('countLimit')==COUNT_LIMIT and cap.get('countRange')==[-1,COUNT_LIMIT]
        and all(cap.get(k)is True for k in('nullable','positiveCountsAdmitted','wholeGrammarAdmitted',
            'elementGrammarAdmitted','freshListsAdmitted','actualCallbackEqualsCanonicalRequired'))
        and cap.get('reusedListsRequireInitialCount')==0 and cap.get('liveFormatterSelectionObserved')is False
        and cap.get('canonicalAdapterTargetRva')==element['canonicalAdapterTargetRva']
        and cap.get('formatterDeserializeMethodDefinition')==element['formatterDeserializeMethodDefinition']
        and type(cap.get('packableReaderMethodDefinition'))is int and cap['packableReaderMethodDefinition']>=0
        and type(cap.get('packableReaderTargetRva'))is int and cap['packableReaderTargetRva']>0)
    return cap


def validate_component(component,pins):
    need('own-composed-weighted-list',isinstance(component,dict)and component.get('schema')==SCHEMA
        and component.get('status')=='validated-conditional-weighted-sp-idle-lists'
        and component.get('nativeInputs')==pins and component.get('capability')==CAPABILITY
        and component.get('requiredExternalCapabilities')==[]
        and component.get('parentFieldAdmitted')is False and component.get('wholeOwnerAdmitted')is False)
    caps=component.get('capabilities',{})
    need('exact-closed-capabilities',set(caps)=={CAPABILITY,ELEMENT_CAPABILITY})
    cap=require_capabilities(caps[CAPABILITY],caps[ELEMENT_CAPABILITY])
    binding=component.get('actualBinding',{});request=binding.get('typedRequest',{})
    need('own-parent-binding',binding.get('memberIndex')==MEMBER_INDEX and binding.get('fieldName')==FIELD_NAME
        and binding.get('typeName')==LIST and binding.get('sourceTargetRva')==cap['packableReaderTargetRva']
        and isinstance(request.get('methodSpec'),list)and len(request['methodSpec'])==3
        and request['methodSpec'][0]==cap['packableReaderMethodDefinition']
        and(request.get('tag'),request.get('typeName'),request.get('methodName'),request.get('classArguments'),request.get('methodArguments'))==
            (6,'MemoryPack.MemoryPackReader','ReadPackable',[],[LIST]))
    return dict(capability=CAPABILITY,capabilities=norm(caps),requiredExternalCapabilities=[])


def derive(image,pins,*,parent_source,member_index):
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context,validate_generic_contexts
    from scripts.game_data.il2cpp.formatter_value_paths import deserialize_slot
    from scripts.game_data.il2cpp.generic_entries import GenericEntries
    from scripts.game_data.il2cpp.initializer_control import control_transfer
    from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
    from scripts.game_data.il2cpp.rgctx_symbols import ContextSymbols
    from scripts.game_data.memorypack import pointer_param as pointer,primitive_param,scalar_param_native as scalar
    from scripts.game_data.memorypack import buff_ptr_sources as bp,event_args_paths,float_list_sources
    from scripts.game_data.memorypack.reference_param_profile import derive_pair
    from scripts.game_data.memorypack.skill_value_list_context import derive as list_context,bind_list_add_abi
    from scripts.game_data.memorypack.skill_shared_sequence_sources import _fast_barrier
    from scripts.game_data.memorypack.vector_layout import vector_recorder
    from scripts.game_data.memorypack.levelscript_module_value_transfer_programs import null_program
    from scripts.game_data.memorypack.leveldata_line_transfer_sources import nonnull_program,conversion_program
    from scripts.game_data.memorypack.leveldata_line_list_sources import add_program
    from scripts.game_data.memorypack.leveldata_vector_tuple_list_sources import capacity_program,normal_call_after
    from scripts.game_data.memorypack.levelscript_interactive_sources import dictionary_header_program
    from scripts.game_data.memorypack.counted_loop_sources import prove_induction
    from scripts.game_data.memorypack.value_callback_slot_sources import program as dispatch_slot5

    _publication_gate(image,pins);base=image.pe.image_base;ctx=NativeReferenceContext(image);md=image.metadata;ge=GenericEntries(image)
    read=parent_source['orderedSourceReads'][member_index]
    need('exact-parent-member',parent_source.get('wrappedType')==PARENT and member_index==MEMBER_INDEX
        and read.get('memberIndex')==MEMBER_INDEX and read.get('fieldName')==FIELD_NAME and read.get('declaredType')==LIST)
    image.validate_method_row(parent_source['method']);image.check_windows(parent_source['codeWindows'])
    usage=derive_typed_usage_context(image,read['context']['instructionRva'],label='weightedSpIdle.parent')

    # 1. Nominal 12-byte struct layout + MC3 wrapper
    td=ctx.index.types[TYPE]
    need('nongeneric-plain-value12',ctx.is_value_type(TYPE)and not ctx.is_enum(TYPE)
        and ctx.parent(TYPE)=='System.ValueType'and td.generic_container_index<0)
    inst_fields=[f for f in md.fields_for(td)if not ctx.field_attributes(f.type_index)&16]
    actual_fields=[[md.string(f.name_index),*ctx.field(TYPE+'::'+md.string(f.name_index))[1:]]for f in inst_fields]
    need('exact-three-fields',actual_fields==FIELDS)
    for f,expected_kind in zip(inst_fields,(8,12,8),strict=True):
        scalar.ordinary(image,ctx.type_pointer(f.type_index),expected_kind,'weightedSpIdle.field')
    sizes=image.pe.u64_at_va(int(image.registration['typeDefinitionsSizes'],16)+8*td.index)
    need('boxed28-native12',(image.pe.u32_at_va(sizes),image.pe.u32_at_va(sizes+4))==(28,12))

    wrapper,=[w for w in image.memorypack_wrappers.values()if w.name==WRAPPER]
    need('wrapper-MC3',wrapper.wrapped_type==TYPE and ctx.field(WRAPPER+'::__instance')==(WRAPPER,TYPE,16)
        and[(m.name,m.declared_type)for m in wrapper.members]==list(WIRE_ORDER))
    mm=pointer.methods(image,wrapper);primitive_param.reader_abi(image,ctx,mm['Deserialize'],wrapper)
    scalar.owned_method_abi(image,ctx,mm['GetValue'].index,wrapper.type_definition,(TYPE,17,False),[],'weightedSpIdle.GetValue')
    getter_leaf=pointer.leaf(image,image.method_pointer_va(mm['GetValue']),['8B4218','F20F104210','F20F1101','894108','488BC1','C3'])
    zero_leaves={}
    for name in('.ctor','CreateInstance'):
        m_zero=mm[name];scalar.owned_method_abi(image,ctx,m_zero.index,wrapper.type_definition,('void',1,False),[],'weightedSpIdle.'+name)
        zero_leaves[name]=pointer.leaf(image,image.method_pointer_va(m_zero),['33C0','48894110','894118','C3'])
    pair=derive_pair(image,TYPE,WRAPPER);forwarding=pointer.registered_pair(image,pair,wrapper,label='weightedSpIdle.pair')
    face,=pair['composition']['interfaces'];need('same-owned-getter',face['getValueMethodIndex']==mm['GetValue'].index)
    w_td=md.types[wrapper.type_definition];sec=md.sections['interfaceOffsets'];sec_at=sec.offset+w_td.interface_offsets_start*8
    ordinal=list(struct.iter_unpack('<ii',md.buf[sec_at:sec_at+w_td.interface_offsets_count*8])).index((face['interfaceTypeIndex'],face['interfaceOffset']))

    w_body=pointer.owned(image,image.method_pointer_va(mm['Deserialize']))
    w_paths=[wrapper_program(w_body['regions'],w_body['pointer'],**kw)for kw in({},dict(new=True),dict(null=True))]
    w_syms={}
    for p in w_paths:
        for k,v in p['symbols'].items():need('same-wrapper-symbol:'+k,k not in w_syms or w_syms[k]==v);w_syms[k]=v
    alloc_u=derive_typed_usage_context(image,w_paths[1]['allocation']['site']-base,label='weightedSpIdle.allocate')
    need('own-wrapper-allocation',alloc_u.get('tag')==1 and alloc_u.get('typeName')==WRAPPER)
    offsets=scalar.reader_offsets(image,'weightedSpIdle');rec=vector_recorder(image)
    primitive_param.object_header_source(image,rec(w_syms['header']-base,fragments=True),offsets)
    scalar.integer_source(image,rec(w_syms['int32']-base,fragments=True),offsets,'weightedSpIdle.int32',width=4)
    primitive_param.single_source(image,rec(w_syms['single']-base,fragments=True),offsets)
    w_barrier=_fast_barrier(image,w_syms['barrier'])

    # 2. Canonical GenericMemoryPackFormatter<WeightedSpIdle, object>
    adapter_ctx,adapter_ctx_proof=bp._adapter_context(image,ge)
    registrations={};sources={'wrapper':w_body};c_syms={}
    for role,name in(('canonical','Deserialize'),('nonnull','DeserializeNotNull')):
        gm_m=bp._definition(image,'Beyond.MemoryPack.GenericMemoryPackFormatter`2',name)
        reg=ge.resolve(gm_m.index,[TYPE,'object'],[]);registrations[role]=reg;sources[role]=pointer.owned(image,reg['pointer'])
    canon_paths=[canonical_program(sources['canonical']['regions'],registrations['canonical']['pointer'],**kw)
        for kw in({},dict(create=False),dict(null=True))]
    for p in canon_paths:
        for k,v in p['symbols'].items():need('same-canonical-symbol:'+k,k not in c_syms or c_syms[k]==v);c_syms[k]=v
    need('same-nonnull-target',c_syms['nonnull']==registrations['nonnull']['pointer'])
    nn_calls=[control_transfer(r)['target']for r in sources['nonnull']['rows']if bytes.fromhex(r['bytes'])[:1]==b'\xe8']
    need('nonnull-six-calls',len(nn_calls)>=6 and nn_calls[0]==nn_calls[3])
    c_syms.update(resolve=nn_calls[0],wrapperProvider=nn_calls[1],wrapperInvoke=nn_calls[2],indexed=nn_calls[4],conversion=nn_calls[5])
    for role in('readNull','conversion','wrapperInvoke'):sources[role]=pointer.owned(image,c_syms[role])
    conv_calls=[control_transfer(r)['target']for r in sources['conversion']['rows']if bytes.fromhex(r['bytes'])[:1]==b'\xe8']
    need('conversion-prepare',bool(conv_calls));c_syms['prepare']=conv_calls[0]
    nn_paths=[nonnull_program(sources['nonnull']['regions'],registrations['nonnull']['pointer'],c_syms,wrapper_null=n)for n in(False,True)]
    conv_proof=conversion_program(sources['conversion']['regions'],c_syms['conversion'],c_syms['prepare'],ordinal=ordinal)
    invoke_proof=deserialize_slot(sources['wrapperInvoke']['regions'],c_syms['wrapperInvoke'],prepare=c_syms['prepare'],
        callback=image.method_pointer_va(md.methods[face['formatterDeserializeMethodIndex']]))
    null_paths=[null_program(sources['readNull']['regions'],c_syms['readNull'],null=n,near=True)for n in(False,True)]
    null_syms=null_paths[0]['symbolTargets']|null_paths[1]['symbolTargets']
    peek_src=pointer.owned(image,null_syms['peek']);peek_proof=event_args_paths.peek(peek_src['regions'],null_syms['peek'],offsets)
    need('same-null-header',null_syms['header']==w_syms['header'])
    need('same-type-handle',c_syms['typeHandle']==base+pair['registration']['helperMethods']['typeFromHandle'][3])

    # 3. Closed ListFormatter<WeightedSpIdle>
    l_ctx,l_body=list_context(image,pins,typed_request=usage,call_target=base+read['sourceTargetRva'],element_type=TYPE)
    l_cases=[(-1,False),*((n,b)for n in(0,1,2,3)for b in(True,False))]
    l_paths=[list_program(l_body['regions'],l_body['pointer'],count=n,new=b)for n,b in l_cases]
    l_syms={}
    for p in l_paths:
        for k,v in p['symbols'].items():need('same-list-symbol:'+k,k not in l_syms or l_syms[k]==v);l_syms[k]=v
    fresh_positive=[p for p in l_paths if p['countWitness']>=0 and p['newList']]
    reused_positive=[p for p in l_paths if p['countWitness']>=0 and not p['newList']]
    ind_fresh=prove_induction(fresh_positive,initial='33ed',increment='ffc5',comparison='413bec',counter='ebp',
        saved_count='R12D',max_count=COUNT_LIMIT,backedge_sites=[fresh_positive[-1]['actualBackedgeVa']])
    ind_reused=prove_induction(reused_positive,initial='33ed',increment='ffc5',comparison='413bec',counter='ebp',
        saved_count='R12D',max_count=COUNT_LIMIT,backedge_sites=[reused_positive[-1]['actualBackedgeVa']])
    slots={r['relativeSlot']:r for r in l_ctx['context']['entries']}
    ctor_reg=ge.resolve(slots[1]['methodSpec'][0],[TYPE],[])
    need('exact-closed-constructor',ctor_reg['pointer']==l_syms['constructor'])
    l_offsets=dict(offsets,totalLength=ctx.field('MemoryPack.MemoryPackReader::totalLength')[2]-16)
    hdr_src=pointer.owned(image,l_syms['header']);hdr_proof=dictionary_header_program(hdr_src['regions'],l_syms['header'],l_offsets)
    add_src=pointer.owned(image,l_syms['Add']);add_proof=add_program(add_src['regions'],l_syms['Add'])
    add_abi=bind_list_add_abi(image,slots[6]['methodSpec'][0])
    defs=dict(list=l_ctx['registration']['methodDefinitionIndices'][0],
        callback=registrations['canonical']['methodDefinitionIndices'][0],capacity=slots[1]['methodSpec'][0],
        Add=slots[6]['methodSpec'][0],Clear=slots[2]['methodSpec'][0])
    abis=float_list_sources._method_abis(image,ctx,defs,l_ctx['context'])
    ctor_src=pointer.owned(image,l_syms['constructor'])
    ctor_cs=dict(context=l_syms['context'],barrier=l_syms['barrier'],
        arrayAllocate=normal_call_after(ctor_src['rows'],'mov rcx, rax',preceding='8bd3'))
    ctors=[capacity_program(ctor_src['regions'],ctor_src['pointer'],ctor_cs,positive=n)for n in(False,True)]
    disp_src=pointer.owned(image,l_syms['dispatch'])
    disp_proof=[canonical_program(disp_src['regions'],l_syms['dispatch'],dispatch=True,
        canonical_target=registrations['canonical']['pointer'],**kw)for kw in({},dict(create=False),dict(null=True))]
    disp_syms=disp_proof[0]['symbols']
    need('same-dispatch-and-canonical-helpers',all(disp_syms[k]==c_syms[k]for k in('prepare','readNull','typeHandle','creationTest','activate','nonnull'))
        and disp_proof[0]['metadataReadyFlag']==canon_paths[0]['metadataReadyFlag']
        and l_syms['barrier']==w_syms['barrier']and l_syms['context']==c_syms['indexed'])
    prov_ctx=ContextSymbols(image).context(slots[3]['methodSpec'][0],is_method=True)
    validate_generic_contexts(image,[prov_ctx],label='weightedSpIdle.provider')

    elem_cap=dict(typeName=TYPE,wrapperName=WRAPPER,originalTypeDefinition=td.index,memberCount=3,
        orderedFieldNames=[n for n,_ in WIRE_ORDER],managedBytes=12,valueStorageKind='value12',
        referenceLaneOffsets=[],paddingByteRanges=[],valueFields=FIELDS,wholeGrammarAdmitted=True,
        nullable=True,nullMarker=255,nullWireBytes=1,nullReturnsDefaultValue=True,positiveWireBytes=13,
        ordinaryOriginalCallbackAdmitted=True,ordinaryOriginalReadValueAdmitted=False,
        ownConcreteGetterSemanticsProved=True,ownConcreteFactorySemanticsProved=True,
        canonicalAdapterTargetRva=registrations['canonical']['pointer']-base,
        formatterDeserializeMethodDefinition=face['formatterDeserializeMethodIndex'],
        actualContainingRouteAdmitted=False,runtimeAnimationProved=False)
    list_cap=dict(typeName=LIST,closedListType=LIST,elementType=TYPE,elementValueType=True,
        elementCapability=ELEMENT_CAPABILITY,managedElementBytes=12,headerBytes=4,
        countLimit=COUNT_LIMIT,countRange=[-1,COUNT_LIMIT],nullable=True,positiveCountsAdmitted=True,
        wholeGrammarAdmitted=True,elementGrammarAdmitted=True,freshListsAdmitted=True,
        reusedListsRequireInitialCount=0,actualCallbackEqualsCanonicalRequired=True,
        liveFormatterSelectionObserved=False,
        canonicalAdapterTargetRva=elem_cap['canonicalAdapterTargetRva'],
        formatterDeserializeMethodDefinition=elem_cap['formatterDeserializeMethodDefinition'],
        packableReaderMethodDefinition=usage['methodSpec'][0],packableReaderTargetRva=read['sourceTargetRva'],
        parentFieldAdmitted=False,wholeOwnerAdmitted=False)
    require_capabilities(list_cap,elem_cap)
    result=norm(dict(schema=SCHEMA,status='validated-conditional-weighted-sp-idle-lists',nativeInputs=pins,
        capability=CAPABILITY,capabilities={CAPABILITY:list_cap,ELEMENT_CAPABILITY:elem_cap},
        requiredExternalCapabilities=[],
        actualBinding=dict(memberIndex=MEMBER_INDEX,fieldName=FIELD_NAME,typeName=LIST,
            typedRequest=usage,sourceTargetRva=read['sourceTargetRva'],instruction=read['instruction']),
        proof=dict(wrapperPaths=w_paths,getterLeaf=getter_leaf,zeroLeaves=zero_leaves,pair=pair,forwarding=forwarding,
            adapterContext=adapter_ctx,adapterContextProof=adapter_ctx_proof,registrations=registrations,
            canonicalPaths=canon_paths,nonnullPaths=nn_paths,conversion=conv_proof,wrapperInvocation=invoke_proof,
            readNullPaths=null_paths,peek=peek_proof,listContext=l_ctx,listPaths=l_paths,
            inductionFresh=ind_fresh,inductionReused=ind_reused,listHeader=hdr_proof,add=add_proof,addAbi=add_abi,
            methodAbis=abis,capacities=ctors,dispatch=disp_proof,providerContext=prov_ctx,barrier=w_barrier),
        parentFieldAdmitted=False,wholeOwnerAdmitted=False))
    validate_component(result,pins)
    bind_member(parent_source,parent_source['sourceScope'],read,pins,usage,result,CAPABILITY)
    _publication_gate(image,pins)
    return result


def bind_member(full,scope,read,pins,usage,component,capability=CAPABILITY):
    own=validate_component(component,pins);cap=own['capabilities'][CAPABILITY];index=read.get('memberIndex')
    need('exact-parent-weighted-list-field',full.get('wrappedType')==PARENT and index==MEMBER_INDEX
        and read.get('fieldName')==FIELD_NAME and read.get('declaredType')==LIST
        and full.get('schema')=='endfield.generated-concrete-reader-source.v1'and full.get('nativeInputs')==pins
        and full.get('completeSelectedCallerAdmitted')is True and full.get('sourceScope')==scope
        and full['orderedSourceReads'][index]==scope['events'][index]==read
        and read.get('kind')=='reference:'+LIST and read.get('context',{}).get('methodName')=='ReadPackable'
        and read['context'].get('methodSpec')==usage.get('methodSpec')
        and read['context'].get('instructionRva')==usage.get('instructionRva')
        and component['actualBinding']['typedRequest']==usage and capability==CAPABILITY
        and read.get('sourceTargetRva')==cap['packableReaderTargetRva'])
    raw=bytes.fromhex(read['instruction'][1])
    need('actual-E8-to-ReadPackable',len(raw)==5 and raw[0]==232
        and read['instruction'][0]+5+int.from_bytes(raw[1:],'little',signed=True)==read['sourceTargetRva'])
    setter=full['setters'][index]
    need('whole-list-reference-setter',setter.get('incomingValueStoredUnchanged')is True
        and setter.get('storedBytes')==8 and setter.get('targetField')==PARENT+'::'+FIELD_NAME)
    frames=full['programs']
    need('all-four-parent-frames',len(frames)==4
        and{(p.get('existing'),p.get('wrapperNull'))for p in frames}=={(False,False),(True,False),(False,True),(True,True)}
        and all(p['frame'].get('entryRspRestored')is True and p['frame'].get('allWin64IntegerNonvolatilesRestored')is True for p in frames))
    return dict(fieldName=FIELD_NAME,typeName=LIST,capability=CAPABILITY,
        readerMethodDefinition=cap['packableReaderMethodDefinition'],
        sourceTargetRva=read['sourceTargetRva'],allFourParentFramesProved=True)


def read(reader,*,depth=0,budget=None):
    from scripts.game_data.memorypack.animation_extra_record_codec import budget_node,need as cneed
    cneed('bounded-weighted-list-depth',type(depth)is int and 0<=depth<64)
    cap=reader.operation.child(CAPABILITY);elem=reader.operation.child(ELEMENT_CAPABILITY)
    require_capabilities(cap,elem)
    at=reader.pos;cneed('complete-weighted-count',at+4<=reader.limit)
    count=struct.unpack_from('<i',reader.data,at)[0]
    cneed('bounded-weighted-count',-1<=count<=COUNT_LIMIT)
    cneed('minimum-weighted-element-bytes',at+4+max(0,count)<=reader.limit)
    budget=budget_node(budget);reader.take(4,CAPABILITY+'.count');entries=[]
    for _ in range(max(0,count)):
        budget_node(budget);es=reader.pos;default=reader.peek()==255
        if default:
            reader.take(1,ELEMENT_CAPABILITY+'.default12')
            fields=[dict(fieldName=n,rawHex='00000000')for n in elem['orderedFieldNames']]
        else:
            reader.header(3)
            fields=[dict(fieldName=n,rawHex=reader.take(4,n).hex())for n in elem['orderedFieldNames']]
        item=dict(kind=ELEMENT_CAPABILITY,typeName=TYPE,start=es,end=reader.pos,isNull=False,
            defaultValue=default,defaultManagedValueHex='00'*12 if default else None,fields=fields,
            runtimeAnimationProved=False,containingRouteClaimed=False)
        reader.records.append(item);entries.append(item)
    result=dict(kind=CAPABILITY,typeName=LIST,start=at,end=reader.pos,isNull=count==-1,
        count=count,elements=entries,runtimeAnimationProved=False,containingRouteClaimed=False)
    reader.records.append(result);return result
