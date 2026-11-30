"""Current reference ReadPackable clone; runtime cache/provider choice is conditional."""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath


def read_packable(regions,entry,s):
 g=BytesPath(regions,entry);g.take('48894c2408','53','55','56','57','4154','4155','4156','4157','4881ecc8000000','488bda','488bf9','48837a3800');g.branch('75',True,1);g.take('488b4338','488b18','48837b3800');g.branch('75',True,1);g.take('4533ed','4c89ac2428010000');provider=g.relative('488b0d');g.take('4439a9e0000000');g.branch('75',True,1);g.take('488b4338','488b28','48896c2430','4c396d38');g.branch('75',True,1)
 g.take('488b5d38','488b1b');type_class=g.relative('488b0d');g.take('4439a9e0000000');g.branch('75',True,1);image_base=g.relative('4c8d35');g.take('4885db');g.branch('0f84',False);g.take('4439a9e0000000');g.branch('75',True,1);g.take('b201','488bcb');g.call(s['classFromType']);g.take('488d5820','48899c2418010000');cache=g.relative('488b3d');g.take('488b8f80000000');enter=g.relative('ff15');g.take('90','488b4740','483b4738');g.branch('75',True,1)
 g.take('498bed','4c8b7f48','49ffcf','488bcb');g.call(s['hash']);g.take('488bd8','488b7768','448b7750','4c8b6738','4923df','488d145b','443b34d6');g.branch('75',True,1);g.take('4d85e4');g.branch('74',True,1);g.take('488d145b','833cd600');g.branch('75',False,1);g.take('488b54d608','488b8c2418010000');g.call(s['compare']);g.take('85c0');g.branch('74',True,1)
 g.take('4883fbff');g.branch('74',False,1);g.take('488d0c5b','488d14ce','488b4748','488d0c40','488b4768','488d0cc8','483bd1');g.branch('74',False,1);g.take('488b4a10','488b4770','488b34c8','488b8f80000000');leave=g.relative('ff15');g.take('90','488b6c2430','488bbc2410010000')
 if g.relative('4c8d35')!=image_base:raise ValueError('modelViewPackable.same-image-base')
 g.jump('e9');same_provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('75',True,1);g.take('488bce');g.call(s['backend']);g.take('488bd8','488b4d38','488b4108','f6803801000001');g.branch('75',True,1);g.take('4885db');g.branch('74',False,1);g.take('488bd0','488b0b');g.call(s['assignable']);g.take('84c0');g.branch('74',False,1);g.take('b905000000','4c8d8c2428010000','4c8bc7','488bd3');g.call(s['dispatch']);g.take('488b842428010000','4881c4c8000000','415f','415e','415d','415c','5f','5e','5d','5b','c3')
 if same_provider!=provider:raise ValueError('modelViewPackable.same-provider-class')
 return dict(selectedBytes=g.seen,reader='incoming RCX saved to entry RSP+8 and restored from selected frame RSP+272',methodContext='incoming RDX ReadPackable<T> slot0 -> ReadValue<T> slot0 -> GetFormatter<T>',zeroLocalFromEntryRsp=32,zeroLocalBits=64,formatterSlot=5,callbackArguments=dict(receiver='same backend formatter',reader='same incoming Reader',output='same zero-initialized local8'),returnValue='complete same local8 to RAX',entryRspRestored=True,nonvolatileRegistersRestored=['rbx','rbp','rsi','rdi','r12','r13','r14','r15'],directReaderWrites=0,cache=dict(cell=cache,enterCell=enter,leaveCell=leave,entryBytes=24,keyOffset=8,valueIndexOffset=16,valueArrayOffset=112,selectedFirstProbe=True),providerClassCell=provider,typeClassCell=type_class,condition='T is a reference type and compatible initialized current MethodInfo contexts are supplied; coherent current type-class/byval-key cache with this exact first probe matching T and Type value, normal noninterfering hash/comparison/class/monitor/backend/predicate/preparation/callback Win64 effects; backend returns the selected compatible formatter and callback. Generic-instance hash semantics, cache contents, runtime inflation/live/default provider choice and all unselected paths remain unproved.')



PACKABLE_EVENTS=[('mov','$providerClass'),('mov','$typeClass'),('call','$classFromType'),('mov','$cache'),
    ('icall','$enter'),('call','$hash'),('call','$compare'),('call','$compare'),('icall','$leave'),
    ('mov','$providerClass'),('cmp','$providerReady'),('mov','$providerClass'),('call','$backend'),
    ('imm','edx',1),('call','$context'),('call','$assignable'),('imm','ecx',5),('call','$dispatch'),('ret',)]


def read_packable_events_from_rows(family_decoded_rows,entry_va,s):
    from scripts.game_data.il2cpp.ordered_events import events_from_rows,match
    va=lambda r:int(r['va'],16)if isinstance(r['va'],str)else r['va']
    ordered=sorted(family_decoded_rows,key=va)
    got=match(events_from_rows(ordered,label='modelViewPackable.events'),PACKABLE_EVENTS,label='modelViewPackable.events')
    for key in('classFromType','hash','compare','backend','assignable','dispatch'):
        if got[key]!=s[key]:raise ValueError(f'modelViewPackable.events.symbol:{key}:{got[key]:#x}!={s[key]:#x}')
    rows=[]
    for r in ordered:
        rows.append(r)
        if str(r['text']).startswith('ret'):break
    texts=[str(r['text'])for r in rows]
    def at_call(target):
        hits=[i for i,t in enumerate(texts)if t==f'call {target:#x}']
        if len(hits)!=1:raise ValueError(f'modelViewPackable.events.call-site:{target:#x}:{len(hits)}')
        return hits[0]
    b=at_call(s['backend']);a=at_call(s['assignable']);d=at_call(s['dispatch'])
    need=lambda name,ok:None if ok else(_ for _ in()).throw(ValueError('modelViewPackable.events.'+name))
    need('backend-argument',texts[b-1].startswith('mov rcx, ')and texts[b-1]!='mov rcx, rax')
    holder=texts[b+1].split()[1].rstrip(',');need('backend-result',texts[b+1]=='mov '+holder+', rax')
    need('assignable-arguments',texts[a-2:a]==['mov rdx, rax',f'mov rcx, [{holder}]'])
    need('assignable-predicate',texts[a+1:a+3]==['test al, al',texts[a+2]]and texts[a+2].startswith('je '))
    local=texts[d-3].split(', ',1)
    need('dispatch-arguments',texts[d-4]=='mov ecx, 0x5'and local[0]=='lea r9'and texts[d-1]==f'mov rdx, {holder}'and texts[d-2].startswith('mov r8, '))
    need('dispatch-result',texts[d+1]=='mov rax, '+local[1])
    zero=[t for t in texts if t==f'mov qword {local[1]}, 0x0']
    need('zero-local',len(zero)==1)
    site=next(va(rows[i])for i in range(b-1,-1,-1)if f'=> {got["providerClass"]:#x}]'in texts[i])
    return dict(profile='reference-read-packable-inlined-backend.v1',entry=entry_va,eventsMatched=len(PACKABLE_EVENTS),
        providerClassCell=got['providerClass'],providerSite=site,providerReadyFlag=got['providerReady'],
        typeClassCell=got['typeClass'],cache=dict(cell=got['cache'],enterCell=got['enter'],leaveCell=got['leave']),
        contextHelper=got['context'],formatterSlot=5,zeroLocalStores=zero,dispatchLocal=local[1],
        backendInlined=True,returnValue='complete dispatch local8 to RAX',evidenceBoundary='direct structural',
        condition='T is a reference type and compatible initialized current MethodInfo contexts are supplied; coherent current type cache whose probe matches T; normal noninterfering hash/compare/monitor/backend/context/predicate/callback Win64 effects. Register dataflow outside the pinned rows, cache contents, runtime inflation/live/default provider choice and all unselected paths remain unproved.')


def read_packable_events(image,entry_rva,s):
    """Codegen-agnostic proof of the reference ReadPackable clone whose backend forwarder is inlined."""
    from scripts.game_data.il2cpp.field_events import family_rows
    return read_packable_events_from_rows(family_rows(image,entry_rva),image.pe.image_base+entry_rva,s)


def backend_forwarder(regions,entry,backend):
 g=BytesPath(regions,entry);g.take('4053','4883ec20');flag=g.relative('803d');g.take('00','488bd9');g.branch('74',False,1);site=g.at;provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('74',False,1);g.take('488bcb','4883c420','5b')
 if g.relative('e9')!=backend:raise ValueError('modelViewPackable.backend-tail-target')
 return dict(selectedBytes=g.seen,providerClassCell=provider,providerSite=site,metadataReadyFlag=flag,typeArgument='same incoming RCX preserved in RBX and restored before tail call',result='same backend full RAX result via tail return',normalTailReturn=True,condition='Ready provider metadata/class and ordinary Win64 backend ABI; hidden MethodInfo unused by this selected transfer.')


def validate_components(image,pins,fact,reference_routes):
 """The owner selects the image and freshly binds each closed reference T/caller."""
 import copy
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 from scripts.game_data.il2cpp.rgctx_symbols import ContextSymbols
 from scripts.game_data.il2cpp.generic_entries import GenericEntries
 from scripts.game_data.memorypack.scalar_param_native import need
 from scripts.game_data.memorypack.packable_reference_sources import validate_packable_context
 from scripts.game_data.memorypack.read_value_reference_sources import validate_read_value_context
 from scripts.game_data.memorypack.reference_adapter_sources import validate_reference_routes
 def check(name,expected,actual):need('modelViewPackable',name,expected,actual)
 def fail(name,expected,actual):raise ValueError(f'modelViewPackable.{name}:expected={str(expected)[:260]}:actual={str(actual)[:260]}')
 check('schema',True,fact.get('schema')in('endfield.modelview-packable-source-component.v1','endfield.modelview-packable-source-component.v2'));check('selected-pins',pins,fact['nativeInputs']);base=image.pe.image_base;entry=base+fact['entryRva'];expected=sorted(tuple(r['runtimeTriple'][:2])for r in image.unwind_index.family(fact['entryRva'])['ranges']);check('complete-owned-ranges',expected,sorted((w['startRva'],w['endRva'])for w in fact['ownedWindows']));image.check_windows(fact['ownedWindows'],label='modelViewPackable')
 core=copy.deepcopy(reference_routes);core['wrappers']=[];common=validate_reference_routes(image,core,[]);symbols={k:base+v for k,v in core['symbolRvas'].items()};regions=[(base+w['startRva'],image.pe.bytes_at_va(base+w['startRva'],w['endRva']-w['startRva']))for w in fact['ownedWindows']];forward=fact.get('backendForwarder')
 if forward is None:
  proof=read_packable_events(image,fact['entryRva'],symbols);forward_proof=dict(inlined=True,providerClassCell=proof['providerClassCell'],providerSite=proof['providerSite'],metadataReadyFlag=proof['providerReadyFlag'])
 else:
  check('backend-owned-ranges',sorted(tuple(r['runtimeTriple'][:2])for r in image.unwind_index.family(forward['entryRva'])['ranges']),sorted((w['startRva'],w['endRva'])for w in forward['windows']));image.check_windows(forward['windows'],label='modelViewPackable.backend');backend_regions=[(base+w['startRva'],image.pe.bytes_at_va(base+w['startRva'],w['endRva']-w['startRva']))for w in forward['windows']];forward_proof=backend_forwarder(backend_regions,base+forward['entryRva'],symbols['backend']);symbols['backend']=base+forward['entryRva'];proof=read_packable(regions,entry,symbols);check('same-backend-provider',proof['providerClassCell'],forward_proof['providerClassCell'])
 ctx=NativeReferenceContext(image);md=image.metadata;reader=ctx.index.types['MemoryPack.MemoryPackReader'];provider=ctx.index.types['MemoryPack.MemoryPackFormatterProvider'];methods={}
 for name,owner in(('ReadPackable',reader),('ReadValue',reader),('GetFormatter',provider)):
  method,=[m for m in md.methods_for(owner)if md.string(m.name_index)==name and m.parameter_count==0];methods[name]=method
 backend_method,=[m for m in md.methods_for(provider)if md.string(m.name_index)=='GetFormatter'and m.parameter_count==1];parameter,=md.parameters_for(backend_method);check('backend-Type-signature',(True,'MemoryPack.IMemoryPackFormatter','System.Type'),(bool(backend_method.flags&16),ctx.type_name(backend_method.return_type),ctx.type_name(parameter.type_index)));from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context;usage=derive_typed_usage_context(image,forward_proof['providerSite']-base,label='modelViewPackable.backend');check('backend-provider-class',('MemoryPack.MemoryPackFormatterProvider',1),(usage['typeName'],usage['tag']));contexts={name:ContextSymbols(image).context(method.index,is_method=True)for name,method in methods.items()};entries=GenericEntries(image);packable=validate_packable_context(image,contexts['ReadPackable'],methods['ReadValue'].index,entries,fail=fail);value=validate_read_value_context(image,contexts['ReadValue'],contexts['GetFormatter'],entries,fail=fail)
 return dict(status='validated-components',source=proof,backendForwarder=forward_proof,packableContext=packable,valueContext=value,commonReferencePrograms=common,closedReferenceCallerRequired=True,liveProviderSelectionProved=False,wholeOwnerAdmitted=False)
