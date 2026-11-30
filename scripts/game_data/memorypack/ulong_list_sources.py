"""Exact selected current UInt64-list null/zero source; no positive elements."""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath

def source(regions,entry,offsets,symbols,*,count,new=False):
 if type(count)is not int or count not in (-1,0) or type(new)is not bool:raise ValueError('ulongList.selected-count')
 g=BytesPath(regions,entry);cur,rem,adv,used,total=(bytes((offsets[n],)).hex() for n in ('currentPtr','bufferLength','advancedCount','consumed','totalLength'))
 g.take('4c89442418','53','55','57','4154','4155','4156','4883ec28','4533ed','4d8be1','837a'+rem+'04','4d8bf0','488bda','4c896c2468');g.branch('0f8c',False)
 g.take('488b43'+cur,'8b28','8b7b'+rem,'83c7fc');g.branch('0f88',False);g.take('488343'+cur+'04','8343'+adv+'04','8343'+used+'04','897b'+rem,'486343'+used,'488b4b'+total,'482bc8','4863c5','483bc8');g.branch('0f8c',False);g.take('83fdff');g.branch('0f84',count==-1)
 if count==-1:
  g.take('498bce','4d892e');g.call(symbols['barrier'])
 else:
  g.take('4889742460','4c897c2420','4d392e');g.branch('0f85',not new)
  if new:
   g.take('498b4c2420','33d2','488b89c0000000');g.call(symbols['context']);g.take('488bc8');g.call(symbols['allocate']);g.take('488bf8','4885c0');g.branch('0f84',False);g.take('498b4c2420','488b91c0000000','488b4a08','4c396920');g.branch('0f84',False);g.take('85ed');g.branch('0f88',False);g.take('498b442420','488b88c0000000','488b7108','488b4620','488b88c0000000');g.branch('0f84',True)
   g.take('33d2');g.call(symbols['context']);g.take('4439a8e0000000');g.branch('74',False,1);g.take('488b4e20','33d2','488b89c0000000');g.call(symbols['context']);g.take('488b88b8000000','488b01');g.jump('e9');g.take('488d4f10','48894710');g.call(symbols['barrier']);g.take('498bce','49893e');g.call(symbols['barrier'])
  else:
   g.take('498b442420','498b3e','488b88c0000000','488b4110','4c396820');g.branch('75',True,1);g.take('ff471c','44896f18');g.jump('e9')
  provider_owner=g.relative('488b0d');g.take('4439a9e0000000');g.branch('0f84',False);g.take('498b442420','488b88c0000000','488b4918');g.call(symbols['provider']);g.take('4c8bf8','418bf5','85ed');g.branch('0f8e',True);g.take('488b742460','4c8b7c2420')
 g.take('4883c428','415e','415d','415c','5f','5d','5b','c3')
 return dict(selectedBytes=g.seen,collectionCount=count,newList=new,wireCountBytes=4,elementCallbacks=0,providerResultUsed=False,providerOwnerCell=None if count==-1 else provider_owner,reader='incoming RDX retained RBX',output='incoming R8 retained R14',normalFrameAndReturn=True,condition='Actual closed UInt64 ListFormatter with coherent initialized owned contexts, sufficient contiguous input and consistent nonoverflowing reader counters; valid disjoint source/reader/output/frame and ordinary context/allocation/barrier helpers. New-zero inlines the separately proved matching zero-capacity constructor; existing-zero inlines the separately proved matching Clear effects. Zero calls the optimized provider with normal noninterfering return and ignores its result. Null avoids constructor/Clear/provider. Positive elements, cold helpers and live selection remain unproved.')


def source_current(regions,entry,offsets,symbols,*,count,new=False):
 """Current-codegen variant of source(): RBX reader, R12 output, R14 context, R15 zero, EDI count; same selected semantics."""
 if type(count)is not int or count not in (-1,0) or type(new)is not bool:raise ValueError('ulongList.selected-count')
 g=BytesPath(regions,entry);cur,rem,adv,used,total=(bytes((offsets[n],)).hex() for n in ('currentPtr','bufferLength','advancedCount','consumed','totalLength'))
 g.take('48895c2420','56','57','4154','4156','4157','4883ec30','4533ff','4d8bf1','837a'+rem+'04','4d8be0','488bda','4c897c2468');g.branch('0f8c',False)
 g.take('488b43'+cur,'8b38','8b73'+rem,'83c6fc');g.branch('0f88',False);g.take('488343'+cur+'04','8343'+adv+'04','8343'+used+'04','8973'+rem,'486343'+used,'488b4b'+total,'482bc8','4863c7','483bc8');g.branch('0f8c',False);g.take('83ffff');g.branch('0f84',count==-1)
 if count==-1:
  g.take('498bcc','4d893c24');g.call(symbols['barrier']);g.take('488b5c2478')
 else:
  g.take('48896c2460','4c896c2470','4d393c24');g.branch('0f85',not new)
  if new:
   g.take('498b4e20','33d2','488b89c0000000');g.call(symbols['context']);g.take('488bc8');g.call(symbols['allocate']);g.take('488bf0','4885c0');g.branch('0f84',False);g.take('498b4e20','488b91c0000000','488b4a08','4c397920');g.branch('0f84',False);g.take('85ff');g.branch('0f88',False);g.take('498b4620','488b88c0000000','488b6908','488b4520','488b88c0000000');g.branch('0f84',True)
   g.take('33d2');g.call(symbols['context']);g.take('4439b8e0000000');g.branch('74',False,1);g.take('488b4d20','33d2','488b89c0000000');g.call(symbols['context']);g.take('488b88b8000000','488b01');g.jump('e9');g.take('488d4e10','48894610');g.call(symbols['barrier']);g.take('498bcc','49893424');g.call(symbols['barrier'])
  else:
   g.take('498b4620','498b3424','488b88c0000000','488b4110','4c397820');g.branch('75',True,1);g.take('ff461c','44897e18');g.jump('e9')
  provider_owner=g.relative('488b0d');g.take('4439b9e0000000');g.branch('0f84',False);g.take('498b4620','488b88c0000000','488b4918');g.call(symbols['provider']);g.take('4c8be8','418bef','85ff');g.branch('0f8e',True);g.take('488b6c2460','4c8b6c2470','488b5c2478')
 g.take('4883c430','415f','415e','415c','5f','5e','c3')
 return dict(selectedBytes=g.seen,collectionCount=count,newList=new,wireCountBytes=4,elementCallbacks=0,providerResultUsed=False,providerOwnerCell=None if count==-1 else provider_owner,reader='incoming RDX retained RBX',output='incoming R8 retained R12',normalFrameAndReturn=True,condition='Actual closed UInt64 ListFormatter (current codegen: positive loop inlined after the provider) with coherent initialized owned contexts, sufficient contiguous input and consistent nonoverflowing reader counters; valid disjoint source/reader/output/frame and ordinary context/allocation/barrier helpers. New-zero inlines the separately proved matching zero-capacity constructor; existing-zero inlines the separately proved matching Clear effects. Zero calls the optimized provider with normal noninterfering return and its result is consumed only by the untaken positive loop. Null avoids constructor/Clear/provider. Positive elements, cold helpers and live selection remain unproved.')

def derive(image,pins,ctx,entry,body,*,constructor_program):
 import hashlib,json
 from scripts.game_data.contracts import CONTRACTS_DIR
 from scripts.game_data.il2cpp.generic_entries import GenericEntries
 from scripts.game_data.il2cpp.rgctx_symbols import ContextSymbols
 from scripts.game_data.il2cpp.formatter_composition import _vtable,derive_typed_usage_context
 from scripts.game_data.memorypack.list_formatter_base_context import validate_list_formatter_base_context
 from scripts.game_data.memorypack import scalar_param_native as scalar,int_list_sources
 label='ulongList';base=image.pe.image_base;md=image.metadata;entries=GenericEntries(image)
 def need(check,expected,actual):scalar.need(label,check,expected,actual)
 td=ctx.index.types['MemoryPack.Formatters.ListFormatter`1'];method,=[m for m in md.methods_for(td) if md.string(m.name_index)=='Deserialize'];_vtable(image,td.index,5,method.index,label);selected=entries.resolve(method.index,['ulong'],[]);need('closed-entry',selected,entry);need('closed-element-abi',(11,128),(bytes.fromhex(entry['classInstantiation']['arguments'][0]['raw_type_record_hex'])[10],bytes.fromhex(entry['classInstantiation']['arguments'][0]['raw_type_record_hex'])[11]))
 context=ContextSymbols(image).context(td.index)
 def fail(*args):raise ValueError(label+'.context:'+str(args)[:1200])
 typed=validate_list_formatter_base_context(image,context,entries,fail=fail);slots={r['relativeSlot']:r for r in context['entries']};parameters=list(md.parameters_for(method));need('list-abi',(False,2,'void'),(bool(method.flags&16),len(parameters),ctx.type_name(method.return_type)))
 reader=ctx.index.types['MemoryPack.MemoryPackReader'];formal=image.pe.bytes_at_va(ctx.type_pointer(parameters[0].type_index),16);byval=image.pe.bytes_at_va(ctx.type_pointer(reader.byval_type_index),16);need('reader-kinds',(b'\x11\x80',b'\x11\x20'),(byval[10:12],formal[10:12]));need('reader-identity',('MemoryPack.MemoryPackReader','System.ValueType',byval[:8]),(ctx.type_name(parameters[0].type_index),ctx.parent('MemoryPack.MemoryPackReader'),formal[:8]))
 formal=image.pe.bytes_at_va(ctx.type_pointer(parameters[1].type_index),16);byval=image.pe.bytes_at_va(ctx.type_pointer(slots[0]['index']),16);need('list-byref',(b'\x15\x20',b'\x15\x00',byval[:8]),(formal[10:12],byval[10:12],formal[:8]));offsets=scalar.reader_offsets(image,label);offsets['totalLength']=ctx.field('MemoryPack.MemoryPackReader::totalLength')[2]-16
 rows=body['rows'];symbols={}
 current=image.pe.bytes_at_va(body['pointer'],5)==bytes.fromhex('48895c2420');program=source_current if current else source
 for role,previous,following in [('context','mov rcx, [rcx+0xc0]',None),('allocate',None,'mov rsi, rax' if current else 'mov rdi, rax'),('provider','mov rcx, [rcx+0x18]',None),('barrier','mov [r12], r15' if current else 'mov [r14], r13',None)]:
  found=[r for i,r in enumerate(rows) if i and i+1<len(rows) and bytes.fromhex(r['bytes'])[:1]==b'\xe8' and (previous is None or rows[i-1]['text']==previous) and (following is None or rows[i+1]['text']==following)];targets={int(r['va'],16)+5+int.from_bytes(bytes.fromhex(r['bytes'])[1:],'little',signed=True) for r in found};need('helper-unique-target.'+role,1,len(targets));symbols[role]=next(iter(targets))
 programs=[program(body['regions'],body['pointer'],offsets,symbols,count=-1)]+[program(body['regions'],body['pointer'],offsets,symbols,count=0,new=new) for new in (False,True)]
 owner,=[r for r in rows if bytes.fromhex(r['bytes'])[:3]==b'\x48\x8b\x0d' and int(r['va'],16)+7+int.from_bytes(bytes.fromhex(r['bytes'])[3:],'little',signed=True)==programs[1]['providerOwnerCell']];owner_usage=derive_typed_usage_context(image,int(owner['va'],16)-base,label=label+'.provider-owner');need('provider-owner',(1,'MemoryPack.MemoryPackFormatterProvider'),(owner_usage['tag'],owner_usage['typeName']))
 ctor_spec=slots[1]['methodSpec'];clear_spec=slots[2]['methodSpec'];ctor_method=md.methods[ctor_spec[0]];need('constructor-declaration',('System.Collections.Generic.List`1','.ctor',False,'void',['int']),(image.type_name(ctor_method.declaring_type),md.string(ctor_method.name_index),bool(ctor_method.flags&16),ctx.type_name(ctor_method.return_type),[ctx.type_name(p.type_index) for p in md.parameters_for(ctor_method)]));need('constructor-no-method-args',-1,ctor_spec[2]);need('constructor-owned-var',[a.type_pointer_va for a in image.instantiations.resolve(clear_spec[1]).arguments],[a.type_pointer_va for a in image.instantiations.resolve(ctor_spec[1]).arguments])
 helpers={}
 for slot,role in ((1,'constructor'),(2,'clear')):
  closed=entries.resolve(slots[slot]['methodSpec'][0],['ulong'],[]);need('same-element.'+role,[a['raw_type_record_hex'] for a in entry['classInstantiation']['arguments']],[a['raw_type_record_hex'] for a in closed['classInstantiation']['arguments']]);pointer=closed['pointer'];windows=[];regions=[]
  if role=='constructor':ranges=[p['runtimeTriple'][:2] for p in image.unwind_index.family(pointer-base)['ranges']]
  else:ranges=[(pointer-base,pointer-base+11)]
  for a,b in ranges:
   raw=image.pe.bytes_at_va(base+a,b-a);windows.append(dict(startRva=a,endRva=b,sha256=hashlib.sha256(raw).hexdigest().upper()));regions.append((base+a,raw))
  proof=constructor_program(regions,pointer,context=symbols['context'],barrier=symbols['barrier']) if role=='constructor' else int_list_sources.clear(regions,pointer);helpers[role]=dict(registration=closed,windows=windows,source=proof)
 clear_method=md.methods[clear_spec[0]];need('clear-declaration',('System.Collections.Generic.List`1','Clear',False,'void',0),(image.type_name(clear_method.declaring_type),md.string(clear_method.name_index),bool(clear_method.flags&16),ctx.type_name(clear_method.return_type),clear_method.parameter_count));need('same-inline-clear-effects',(24,28),(helpers['clear']['source']['countSlot'],helpers['clear']['source']['versionSlot']))
 list_owner=ctx.index.types['System.Collections.Generic.List`1'];list_context=ContextSymbols(image).context(list_owner.index);list_slot,=[r for r in list_context['entries'] if r['relativeSlot']==0];need('constructor-list-type',(2,'System.Collections.Generic.List`1'),(list_slot['kind'],list_slot['type']['definition']['name']));argument,=list_slot['type']['classArguments'];need('constructor-list-var',(list_owner.index,0),(argument['parameterOwner']['typeIndex'],argument['parameterOwner']['ordinal']));static=[f for f in md.fields_for(list_owner) if ctx.field_attributes(f.type_index)&16 and not ctx.field_attributes(f.type_index)&64];need('sole-stored-static',1,len(static));empty=static[0];raw=image.pe.bytes_at_va(ctx.type_pointer(empty.type_index),16);need('static-array-owned-var',(29,0,argument['typePointerVa']),(raw[10],raw[11],int.from_bytes(raw[:8],'little')))
 common=json.loads((CONTRACTS_DIR/'levelscript_int_list_native.json').read_bytes());need('context-helper-inputs',pins,common['nativeInputs']);record=common['bodies']['contextResolver'];need('actual-context-helper',record['entryRva'],symbols['context']-base);image.check_windows(record['windows'],label=label+'.context-helper');context_regions=[(base+w['startRva'],image.window_bytes(w)) for w in record['windows']];helper_proof=int_list_sources.initialized_class(context_regions,base+record['entryRva'],indexed=True)
 return dict(listContext=context,typedBase=typed,readerOffsets=offsets,helperRvas={k:v-base for k,v in symbols.items()},programs=programs,providerOwner=owner_usage,constructorContext=list_context,helpers=helpers,contextResolver=record,contextResolverProof=helper_proof,staticArrayField=dict(name=md.string(empty.name_index),type=ctx.type_name(empty.type_index),rawTypeHex=raw.hex().upper(),soleStoredReferenceSlot=True),providerBoundary=dict(actualCallRva=symbols['provider']-base,registeredClosedEntry=entries.resolve(slots[3]['methodSpec'][0],[],['ulong']),resultUsed=False,bodyEquivalenceProved=False,condition='Only a normal noninterfering return for zero is required. No equality with registered provider or live formatter/default selection is claimed.'),boundary='Independent current closed UInt64 list and typed parent source; null/zero only. Inline signed count/cursor and full normal return, initialized context helper, typed constructor and Clear source effects are checked afresh; metadata/allocation/static-empty-array/barrier/provider effects and coherent live contexts remain conditional. Open generic offsets and positive element paths are never substituted.')
