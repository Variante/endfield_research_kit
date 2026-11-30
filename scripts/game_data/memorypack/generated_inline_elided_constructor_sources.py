"""Inline wrapper construction whose empty Original constructor call is elided.

Current codegen drops the call to an Original ``.ctor`` whose whole reachable
body is a call-free, store-free ``ret``; the wrapper constructor and its inlined
caller copy then allocate, store the fresh Original into the typed cache and
base holder through the called write barrier, and run the two same-class
assignability checks inline (null holder, failed predicate and failed
allocation leave through owned non-returning exits). This module proves that
exact caller fragment, through the parent output store, and joins every role
to the freshly derived lifecycle and an independently re-derived empty
Original constructor. Evidence tier: ``exact`` for the selected bytes,
``conditional`` on the warm metadata flags and successful predicates. It does
not prove the caller frame, the child grammar or the barrier's runtime state.
"""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath
from scripts.game_data.memorypack.pooled_string_list_sources import flag
from scripts.game_data.memorypack.generated_inline_constructor_sources import _edge,_nonnull

LABEL='generatedInlineElidedConstructor'
# (wrapper, output) -> (holder register loads/compares/stores, class load, predicate arguments, output store)
PROFILES={('rdi','rsi'):dict(holderLoad='4c8b77',classLoad='4c8b3d',holderTest='4d85f6',
    predicateArgs=('498b0e','498bd7'),cacheStore='4c8977',outputStore=('488bce','48893e'),
    slotLea='488d4f',raxStore='488947',r9Store='4c894f')}

def need(k,c,detail=None):
 if not c:raise ValueError(LABEL+'.'+k+':'+str(detail)[:700])

def matches(fp):
 return(fp.get('constructor')is True and fp.get('originalConstructorCalled')is False and fp.get('strictCast')is None
     and fp.get('inlineStrictCasts')is not None and fp.get('originalConstructorTarget')is None)

def program(regions,entry,*,base_slot,cache_slot,allocator,predicate,barrier,wrapper,output):
 need('explicit-current-register-profile',(wrapper,output)in PROFILES,dict(wrapper=wrapper,output=output))
 p=PROFILES[(wrapper,output)]
 need('independent-current-role-inputs',all(type(v)is int and v>0 for v in(allocator,predicate,barrier))
     and type(base_slot)is int and type(cache_slot)is int and 16<=base_slot<cache_slot<128)
 b,c=bytes((base_slot,)).hex(),bytes((cache_slot,)).hex()
 g=BytesPath(regions,entry);flags=[];ancestors=[]
 for _ in range(2):
  flags.append(flag(g,prefix='803d'));_edge(g,zero=False)
  at=g.at;ancestors.append(dict(instructionVa=at,cellVa=g.relative('488b0d')))
  g.take('83b9e000000000');_edge(g,zero=False)
 at=g.at;allocation=dict(instructionVa=at,cellVa=g.relative('488b0d'));g.call(allocator)
 g.take('4c8bc8','4885c0');null=_nonnull(g);stores=[];barriers=[]
 def store(raw,role,offset):
  at=g.at;g.take(raw);stores.append(dict(instructionVa=at,role=role,offset=offset,bytes=8,sameAllocatedReference=True))
 def collect():barriers.append(g.at);g.call(barrier)
 g.take(p['slotLea']+c);store(p['raxStore']+c,'wrapper-holder',cache_slot);collect()
 g.take(p['slotLea']+b);store(p['r9Store']+b,'wrapper-holder',base_slot);collect()
 g.take(p['holderLoad']+b);classes=[];predicate_sites=[]
 def cls():
  at=g.at;classes.append(dict(instructionVa=at,cellVa=g.relative(p['classLoad'])))
 def compatible():
  g.take(*p['predicateArgs']);predicate_sites.append(g.at);g.call(predicate);g.take('84c0');_edge(g,zero=False)
 cls();g.take(p['holderTest']);_edge(g,zero=False)
 compatible();store(p['cacheStore']+c,'typed-cache-after-compatible-predicate',cache_slot)
 cls();compatible()
 g.take(p['slotLea']+c);collect()
 g.take(p['outputStore'][0]);store(p['outputStore'][1],'parent-output',0);collect()
 need('both-current-exact-Original-class-cells',classes[0]['cellVa']==classes[1]['cellVa']==allocation['cellVa'])
 return dict(selectedBytes=g.seen,selectedEnd=g.at,initializedFlags=flags,ancestorClasses=ancestors,allocation=allocation,
     classUsages=classes,allocatorTarget=allocator,originalConstructorTarget=None,originalConstructorCallElided=True,
     predicateTarget=predicate,predicateSites=predicate_sites,barrierTarget=barrier,barrierCalls=barriers,
     baseHolderOffset=base_slot,typedCacheOffset=cache_slot,wrapperRegister=wrapper,outputRegister=output,holderWrites=stores,
     ownedNullExit=null,completeSelectedConstructionFragment=True,sameFreshOriginalInBothHolders=True,sameFreshWrapperInOutput=True,
     callerFrameProved=False,childGrammarAdmitted=False,metadataInitializationAdmitted=False,
     condition='Both metadata flags and ancestor classes initialized, successful allocation, both successful same-class assignability predicates; each holder and the output store pass through the called write barrier. Cold initialization, null and failed-cast exits are owned and not admitted.')

def derive_fragment(image,pins,*,wrapper,lifecycle,factory,rows,entry,wrapper_register,output_register,barrier):
 from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
 from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 from scripts.game_data.memorypack import generated_member_sources as members,generated_lifecycle_sources as lives
 from scripts.game_data.memorypack import scalar_param_native as scalar
 from scripts.game_data.memorypack.generated_inline_constructor_sources import require_ready_ancestor
 from scripts.game_data.memorypack.skill_passive_map_sources import _barrier
 from scripts.game_data.memorypack.generated_vector_member_sources import selected_rows
 _publication_gate(image,pins);base=image.pe.image_base;ctx=NativeReferenceContext(image);md=image.metadata
 fp=factory['program'];inline=fp['inlineStrictCasts'];sc=factory.get('strictCast')or{}
 need('fresh-owned-inline-class-checks',sc.get('mode')=='owned-inline-factory-class-checks'and sc.get('program')==inline
     and inline.get('successfulPredicateConditional')is True)
 need('one-current-inline-predicate',len({inline['predicateTarget']})==1 and type(inline['predicateTarget'])is int)
 # The elided call is admitted only because the Original constructor is independently a call-free, store-free return.
 td=image.named_type_definitions.get(wrapper.wrapped_type,());need('one-Original-definition',len(td)==1)
 ctors=[m for m in md.methods_for(td[0])if md.string(m.name_index)=='.ctor'and m.parameter_count==0]
 need('one-own-noarg-Original-constructor',len(ctors)==1 and ctors[0].generic_container_index<0)
 scalar.owned_method_abi(image,ctx,ctors[0].index,td[0].index,('void',1,False),[],LABEL+'.OriginalCtor')
 original=lives._original_constructor(image,ctx,ctors[0],wrapper.wrapped_type,pins=pins);leaf=original.get('reachableLeaf')or{}
 need('independently-empty-Original-constructor',original.get('completeReachableEntryProgramProved')is True
     and original.get('constantFieldStores')==[]and leaf.get('stores')==[]and leaf.get('callFree')is True
     and leaf.get('normalReturn')is True and leaf.get('stackUnchanged')is True and leaf.get('allNonvolatileRegistersUnchanged')is True
     and 'tailTargetVa'not in leaf and 'delegatedConstructor'not in original and 'ownedAncestorTail'not in original,original)
 parsed=program([(members.ec.va(r),members.ec.raw(r))for r in rows],entry,base_slot=lifecycle['baseHolder'][2],
     cache_slot=lifecycle['typedCache'][2],allocator=fp['allocationTarget'],predicate=inline['predicateTarget'],barrier=barrier,
     wrapper=wrapper_register,output=output_register)
 need('same-wrapper-constructor-roles',parsed['initializedFlags'][0]==fp['initializedFlag']
     and parsed['allocation']['cellVa']==fp['allocation']['cell']
     and sorted(a['cellVa']for a in parsed['ancestorClasses'])==sorted(u['cell']for u in fp.get('ancestorClassUsages',[]))
     and all(c['cellVa']==fp['allocation']['cell']for c in parsed['classUsages']),
     dict(parsed=parsed['ancestorClasses'],factory=fp.get('ancestorClassUsages')))
 usage=derive_typed_usage_context(image,parsed['allocation']['instructionVa']-base,label=LABEL+'.OriginalAllocation')
 need('same-fresh-exact-Original-class',(usage['tag'],usage['typeName'])==(1,wrapper.wrapped_type))
 classes=[derive_typed_usage_context(image,c['instructionVa']-base,label=LABEL+'.InlineCastClass')for c in parsed['classUsages']]
 need('each-inline-cast-current-same-nominal-class',all((c['tag'],c['typeName'])==(1,wrapper.wrapped_type)for c in classes))
 ancestors=[derive_typed_usage_context(image,a['instructionVa']-base,label=LABEL+'.AncestorClass')for a in parsed['ancestorClasses']]
 for ancestor in ancestors:require_ready_ancestor(factory,ancestor,wrapper.name)
 fields=lives._holder_fields(image,ctx,wrapper.name,[parsed['typedCacheOffset'],parsed['baseHolderOffset']],lives._class_ancestry(ctx,wrapper.wrapped_type))
 selected=selected_rows(rows,parsed['selectedBytes']);collector=_barrier(image,barrier)
 _publication_gate(image,pins)
 return dict(schema='endfield.generated-inline-constructor-fragment.v1',nativeInputs=dict(pins),wrapperName=wrapper.name,wrappedType=wrapper.wrapped_type,
     wrapperConstructorMethod=factory['method'],program=parsed,originalAllocation=usage,castClasses=classes,ancestorClass=ancestors[0],
     ancestorClasses=ancestors,ownedHolderFields=fields,originalConstructor=original,originalConstructorCallElided=True,
     strictCast=dict(family='owned-inline-factory-class-checks',codeWindows=[],program=inline),collector=collector,
     selectedProgram=[members.ec.site(r,base)for r in selected],sameFreshWrapperInOutput=True,
     completeSelectedConstructionFragment=True,callerFrameProved=False,childGrammarAdmitted=False,wholeOwnerAdmitted=False)
