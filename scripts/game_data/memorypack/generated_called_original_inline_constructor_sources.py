"""Exact current direct-holder wrapper construction that calls its Original ctor.

Current codegen inlines a wrapper ``.ctor`` whose independently derived
lifecycle program (``generated_lifecycle_sources`` called-original factory)
allocates the wrapped Original, calls its noarg constructor and stores it in
the sole direct holder at +0x10. Inside the generated reader the same body
appears with the metadata-ready flag compared against a register proved zero
at entry (``cmp byte [rip+flag], dil``), the Original kept in RDI, the wrapper
in R14 and the parent output pointer in RSI.

Only the initialized-flag edge, the non-null allocation edge and the disabled
collector edges are admitted; the metadata-initialization block, the enabled
write-barrier paths and the caller frame are not owned here. The Original
constructor target must equal the factory program's independently decoded
target, whose complete current body is pinned by the lifecycle proof.
"""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath

LABEL='calledOriginalInlineCtor'
REGISTERS={('r14','rsi'):dict(original='rdi',keep='488bf8',holder='49897e10',publish='4c8936',flag='40383d',zero='rdi')}


def need(key,condition,detail=None):
 if not condition:raise ValueError(LABEL+'.'+key+('' if detail is None else ':'+str(detail)[:600]))


def matches(factory_program):
 """Lifecycle shape this module owns: called Original, one direct holder."""
 fp=factory_program
 return(fp.get('originalConstructor')is True and fp.get('baseHolderOffset')==16 and fp.get('typedCacheOffset')is None
  and fp.get('inlineHolderWrites')==[dict(offset=16,bytes=8,sameAllocatedReference=True)]
  and 'strictCast'not in fp and fp.get('normalReturnViaBarrier')is True)


def program(regions,entry,*,initialized_flag,allocator,original_constructor,disabled,wrapper,output):
 from scripts.game_data.memorypack.generated_inline_constructor_sources import _edge,_nonnull
 need('finite-direct-holder-registers',(wrapper,output)in REGISTERS,(wrapper,output))
 need('independently-owned-roles',all(type(v)is int and v>0 for v in(initialized_flag,allocator,original_constructor,disabled)))
 r=REGISTERS[(wrapper,output)];g=BytesPath(regions,entry)
 flag_at=g.at;need('same-own-constructor-ready-flag',g.relative(r['flag'])==initialized_flag);_edge(g,zero=False)
 at=g.at;cell=g.relative('488b0d');allocation=dict(instructionVa=at,cellVa=cell)
 g.call(allocator);g.take(r['keep'],'4885c0');null=_nonnull(g)
 call=g.at;g.take('33d2','488bc8');g.call(original_constructor)
 collector=g.at;need('same-current-disabled-collector',g.relative('8b05')==disabled)
 holder=g.at;g.take(r['holder'],'85c0');_edge(g,zero=True)
 publication=g.at;g.take(r['publish'],'85c0');_edge(g,zero=True)
 return dict(selectedBytes=g.seen,selectedEnd=g.at,initializedFlag=initialized_flag,flagComparisonVa=flag_at,
  flagZeroRegister=r['zero'],allocation=allocation,allocatorTarget=allocator,wrapperRegister=wrapper,outputRegister=output,
  originalRegister=r['original'],baseHolderOffset=16,typedCacheOffset=None,
  originalConstructorCall=dict(instructionVa=call,target=original_constructor,methodInfoArgument='zero-edx'),
  holderWrites=[dict(instructionVa=holder,role='sole-wrapper-holder',offset=16,bytes=8,sameAllocatedReference=True),
   dict(instructionVa=publication,role='parent-output',offset=0,bytes=8,sameFreshWrapper=True)],
  collectorLoadVa=collector,disabledCollectorAddress=disabled,ownedNullExit=null,
  originalConstructorCalled=True,sameFreshOriginalInOwnedHolder=True,sameFreshWrapperInOutput=True,
  completeSelectedConstructionFragment=True,directHolderOnly=True,calledOriginalDirectHolder=True,
  callerFrameProved=False,childGrammarAdmitted=False,metadataInitializationAdmitted=False,enabledCollectorAdmitted=False,
  condition='The exact current Original class is metadata-ready and fresh allocation succeeds; the independently pinned noarg Original constructor runs on it; the sole direct holder receives that fresh Original and the parent output receives the fresh wrapper, with the collector disabled on both stores.')


def derive_fragment(image,pins,*,wrapper,lifecycle,factory,rows,entry,wrapper_register,output_register,barrier,owned_partition):
 from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
 from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 from scripts.game_data.memorypack import generated_member_sources as members,generated_lifecycle_sources as lives
 from scripts.game_data.memorypack.generated_header_sources import _owned_zero_source
 from scripts.game_data.memorypack.generated_vector_member_sources import selected_rows
 from scripts.game_data.memorypack.skill_passive_map_sources import _barrier
 _publication_gate(image,pins);base=image.pe.image_base;ctx=NativeReferenceContext(image)
 fp=factory['program'];original=factory.get('originalConstructor',{})
 need('same-independent-called-original-direct-factory',matches(fp)and lifecycle.get('wrapperName')==wrapper.name
  and lifecycle.get('wrappedType')==wrapper.wrapped_type and lifecycle.get('typeDefinition')==wrapper.type_definition
  and not wrapper.wrapped_is_value_type and type(fp.get('metadata'))is int and type(fp.get('allocationTarget'))is int
  and type(fp.get('originalConstructorTarget'))is int)
 need('independent-pinned-noarg-Original-constructor',original.get('completeCurrentOwnedBodyPinned')is True
  and original.get('normalConstructorReturnRequired')is True and len(original.get('method',[]))==4
  and original['method'][1:3]==[wrapper.wrapped_type,'.ctor']and original['method'][3]+base==fp['originalConstructorTarget']
  and type(original.get('codeWindows'))is list and bool(original['codeWindows']),original.get('method'))
 image.check_windows(original['codeWindows'],label=LABEL+'.OriginalConstructor')
 need('independent-complete-ordinary-constructor-graph',type(owned_partition)is dict and type(owned_partition.get('entryRva'))is int)
 zero_register=REGISTERS.get((wrapper_register,output_register),{}).get('zero')
 zero=_owned_zero_source(rows,base+owned_partition['entryRva'],[entry],zero_register,base,owned_partition)
 collector=_barrier(image,barrier);disabled=base+collector['result']['disabledFlagRva']
 parsed=program([(members.ec.va(r),members.ec.raw(r))for r in rows],entry,initialized_flag=fp['metadata'],
  allocator=fp['allocationTarget'],original_constructor=fp['originalConstructorTarget'],disabled=disabled,
  wrapper=wrapper_register,output=output_register)
 parsed['entryZeroSource']=zero
 usage=derive_typed_usage_context(image,parsed['allocation']['instructionVa']-base,label=LABEL+'.OriginalAllocation')
 need('same-fresh-exact-Original-class',(usage.get('tag'),usage.get('typeName'))==(1,wrapper.wrapped_type)
  and parsed['allocation']['cellVa']==fp.get('allocation',{}).get('cell'),usage)
 fields=lives._holder_fields(image,ctx,wrapper.name,[16],lives._class_ancestry(ctx,wrapper.wrapped_type))
 need('same-only-owned-holder-field',len(fields)==1 and list(fields[0])==list(lifecycle.get('baseHolder',[])),fields)
 selected=selected_rows(rows,parsed['selectedBytes']);_publication_gate(image,pins)
 return dict(schema='endfield.generated-inline-constructor-fragment.v1',nativeInputs=dict(pins),wrapperName=wrapper.name,
  wrappedType=wrapper.wrapped_type,wrapperConstructorMethod=factory['method'],program=parsed,originalAllocation=usage,
  originalConstructor=original,ownedHolderFields=fields,directHolderOnly=True,calledOriginalDirectHolder=True,collector=collector,
  selectedProgram=[members.ec.site(r,base)for r in selected],sameFreshWrapperInOutput=True,
  completeSelectedConstructionFragment=True,callerFrameProved=False,childGrammarAdmitted=False,wholeOwnerAdmitted=False)
