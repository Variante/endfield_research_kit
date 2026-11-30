"""Finite positive STRING list sources with their own actual parent requests.

The existing reviewed declarations remain their original witness domains.
Fresh strict list/callback sources and count induction supply this separate
bounded capability; a reference stride never supplies the element wire codec.
"""
import json
import copy

from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context
from scripts.game_data.il2cpp.rgctx_symbols import validate_claims
from scripts.game_data.memorypack import skill_pooled_string_list_sources as strings
from scripts.game_data.memorypack import reference_list_induction_sources as induction

SCHEMA='endfield.levelscript-positive-string-list-sources.v1'
LIMIT=4096
KINDS=('List<string>','Param<List<string>>')
NPC='Beyond.Gameplay.Core.NpcRuntimeProxyData'
NPC_FIELD='npcGamePlayDataKeyList'
NPC_SR_OWNER='Beyond.Gameplay.LevelNpcData'
NPC_SR_FIELD='additionalSRConfigIds'
NPC_STATE='Beyond.Gameplay.Core.NpcProxyStateData'
NPC_STATE_FIELD='stateMontageConfigs'
NPC_STATE_SCHEMA='endfield.npc-empty-state-montage-list-source.v1'


def need(check,condition):
 if not condition:raise ValueError('positiveStringList.'+check)


def same(a,b):
 return json.dumps(a,sort_keys=True,separators=(',',':'))==json.dumps(b,sort_keys=True,separators=(',',':'))


def _finish(component,pins,kind,parent):
 result=dict(schema=SCHEMA,status='validated-conditional-positive-string-list',nativeInputs=dict(pins),
  codecKind=kind,countLimit=LIMIT,wireCountBytes=4,elementWireBytes=4,
  stringEncoding='int32-pool-index',positiveCountsAdmitted=True,
  wholeOwnerAdmitted=False,parentFieldAdmitted=False,
  proof=dict(collection=component,parent=parent))
 validate(result,pins);return result


def validate(value,pins):
 need('schema-and-selected-inputs',value.get('schema')==SCHEMA and value.get('nativeInputs')==pins
  and value.get('status')=='validated-conditional-positive-string-list')
 need('finite-kind',value.get('codecKind')in(*KINDS,'NpcRuntimeProxyData.'+NPC_FIELD,'LevelNpcData.'+NPC_SR_FIELD))
 need('bounded-wire',type(value.get('countLimit'))is int and value['countLimit']==LIMIT
  and value.get('wireCountBytes')==4 and value.get('elementWireBytes')==4
  and value.get('stringEncoding')=='int32-pool-index'and value.get('positiveCountsAdmitted')is True
  and value.get('wholeOwnerAdmitted')is False and value.get('parentFieldAdmitted')is False)
 c=value['proof']['collection'];p=c['proof'];listing=p['listComponent']
 need('own-full-string-capability',c.get('nativeInputs')==pins and set(c.get('capabilities',{}))=={strings.CAPABILITY}
  and same(c['capabilities'][strings.CAPABILITY],strings.capability(listing,p['stringCallback']))
  and c.get('requiredExternalCapabilities')==['byte-payload'])
 need('own-count-induction',same(induction._certificate(listing['witnessComponent'],count_limit=LIMIT)['induction'],listing['induction'])
  and listing['countRange']==[-1,LIMIT])
 parent=value['proof']['parent'];w=listing['witnessComponent']
 expected_wrapper={'List<string>':'Beyond.MemoryPack.Beyond_Gameplay_Actions_SwitchStringForMemoryPack',
  'Param<List<string>>':'Beyond.MemoryPack.Beyond_Gameplay_Actions_Param_System_Collections_Generic_List_string__ForMemoryPack',
  'NpcRuntimeProxyData.'+NPC_FIELD:'Beyond.MemoryPack.Beyond_Gameplay_Core_NpcRuntimeProxyDataForMemoryPack',
  'LevelNpcData.'+NPC_SR_FIELD:'Beyond.MemoryPack.Beyond_Gameplay_Core_NpcRuntimeProxyDataForMemoryPack'}[value['codecKind']]
 need('finite-parent-wrapper',parent.get('wrapperName')==expected_wrapper)
 if value['codecKind']=='List<string>':need('literal-parent-field',parent.get('fieldName')=='_caseValueList')
 if value['codecKind'].startswith('NpcRuntimeProxyData.'):need('NPC-parent-field',parent.get('fieldName')==NPC_FIELD)
 if value['codecKind'].startswith('LevelNpcData.'):need('NPC-SR-parent-field',parent.get('fieldName')==NPC_SR_FIELD)
 u=parent['typedRequest']
 need('exact-parent-ReadPackable',tuple(u.get(k)for k in('typeName','methodName','classArguments','methodArguments'))
  ==('MemoryPack.MemoryPackReader','ReadPackable',[],[strings.LIST]))
 need('actual-parent-source-join',same(parent['typedRequest'],w['typedRequest'])
  and parent['sourceTargetRva']==w['callTargetRva']and parent['closedListType']==strings.LIST)
 return value


def _component(image,pins,usage,target,kind,**parent):
 c=strings.derive(image,pins,typed_request=usage,call_target=image.pe.image_base+target,count_limit=LIMIT)
 return _finish(c,pins,kind,dict(typedRequest=usage,sourceTargetRva=target,closedListType=strings.LIST,**parent))


def derive(image,pins,*,codec_kind):
 from scripts.game_data.memorypack import pooled_string_list_sources as pooled,null_list_param
 need('finite-kind',codec_kind in KINDS)
 path=CONTRACTS_DIR/'levelscript_pooled_string_list_native.json';raw=path.read_bytes();fact=json.loads(raw)
 need('reviewed-string-inputs',fact['nativeInputs']==pins)
 pooled.validate_components(image,fact)
 if codec_kind=='List<string>':
  parent=fact['parent'];read=parent['selectedPlan'];usage=read['typedContext'];target=read['targetRva']
  binding=dict(wrapperName=parent['wrapperName'],fieldName=parent['field'],parentSource=parent)
 else:
  route=CONTRACTS_DIR/'levelscript_null_list_param_native.json';route_raw=route.read_bytes();routes=json.loads(route_raw)
  need('reviewed-param-inputs',routes['nativeInputs']==pins)
  row,=[r for r in routes['components']if r['codecKind']==codec_kind]
  actual=null_list_param.derive(image,pins,row['profile'],row['valueType'],collection_counts=row['collectionCounts'])
  validate_claims(row['proof'],actual,label='positiveStringList.parent')
  validate_claims(actual,row['proof'],label='positiveStringList.parentDeclaration')
  usage=actual['typedRead'];at,encoded=actual['parent']['instructions'][22];code=bytes.fromhex(encoded)
  need('actual-param-E8',len(code)==5 and code[0]==232)
  target=at+5+int.from_bytes(code[1:],'little',signed=True)
  binding=dict(wrapperName=row['profile']['registration']['wrapperType'],parentSource=actual)
  need('param-contract-bookend',route.read_bytes()==route_raw)
 result=_component(image,pins,usage,target,codec_kind,**binding)
 need('string-contract-bookend',path.read_bytes()==raw)
 return result


def derive_npc(image,pins,fact):
 """The caller has independently validated the complete NPC source contract."""
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 parent,=[p for p in fact['collections']['parents']if p['original']==NPC]
 field,=[f for f in parent['fields']if f['member']['name']==NPC_FIELD]
 need('exact-owned-NPC-field',NativeReferenceContext(image).field(NPC+'::'+NPC_FIELD)[1]==strings.LIST)
 source=parent['source'];image.check_windows(source['windows'],label='positiveStringList.NPCparent')
 base=image.pe.image_base;at=field['callRva'];raw=image.pe.bytes_at_va(base+at,5)
 need('actual-NPC-E8',raw[0]==232 and at+5+int.from_bytes(raw[1:],'little',signed=True)==field['targetRva'])
 usage=derive_typed_usage_context(image,field['usage']['instructionRva'],label='positiveStringList.NPCrequest')
 need('same-NPC-closed-MethodSpec',all(same(usage[k],field['usage'][k])for k in
  ('methodSpec','instructionRva','instructionHex','methodArguments','classArguments','typeName','methodName')))
 return _component(image,pins,usage,field['targetRva'],'NpcRuntimeProxyData.'+NPC_FIELD,
  wrapperName=parent['wrapper'],fieldName=NPC_FIELD,parentSource=source)


def compose_npc_plan(plan,component,pins):
 validate(component,pins)
 need('NPC-only-positive-scope',component['codecKind']=='NpcRuntimeProxyData.'+NPC_FIELD
  and component['proof']['parent']['fieldName']==NPC_FIELD)
 result=copy.deepcopy(plan);field,=[r for r in result['root']if r['name']==NPC_FIELD]
 need('NPC-previous-null-only-field',field.get('type')==strings.LIST and field.get('wire')=='items'
  and field.get('countLimit')==-1 and field.get('element')=={'wire':'unproved'})
 field.update(countLimit=LIMIT,element=dict(wire='pool'),positiveSourceSchema=SCHEMA)
 return result


def derive_npc_additional_sr(image,pins,fact,parent_proof):
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 need('exact-owned-NPC-SR-field',NativeReferenceContext(image).field(NPC_SR_OWNER+'::'+NPC_SR_FIELD)[1]==strings.LIST)
 transfer,=[r for r in parent_proof['fieldTransfers']if r['field']==NPC_SR_FIELD]
 base=image.pe.image_base;at=transfer['sourceCall']-base;raw=image.pe.bytes_at_va(base+at,5)
 need('actual-NPC-SR-E8',raw[0]==232 and base+at+5+int.from_bytes(raw[1:],'little',signed=True)==transfer['target'])
 usage=derive_typed_usage_context(image,int(transfer['contextLoad']['va'],16)-base,label='positiveStringList.NPCSRrequest')
 return _component(image,pins,usage,transfer['target']-base,'LevelNpcData.'+NPC_SR_FIELD,
  wrapperName=fact['parent']['wrapperType'],fieldName=NPC_SR_FIELD)


def compose_npc_additional_sr_plan(plan,component,pins):
 validate(component,pins)
 need('NPC-SR-only-positive-scope',component['codecKind']=='LevelNpcData.'+NPC_SR_FIELD
  and component['proof']['parent']['fieldName']==NPC_SR_FIELD)
 result=copy.deepcopy(plan);field,=[r for r in result['root']if r['name']==NPC_SR_FIELD]
 need('NPC-SR-previous-null-only-field',field.get('type')==strings.LIST and field.get('wire')=='items'
  and field.get('countLimit')==-1 and field.get('element')=={'wire':'unproved'})
 field.update(countLimit=LIMIT,element=dict(wire='pool'),positiveSourceSchema=SCHEMA)
 return result


def derive_npc_empty_state_montage_list(image,pins,fact,parent_proof):
 from scripts.game_data.il2cpp.formatter_composition import _vtable
 from scripts.game_data.il2cpp.generic_entries import GenericEntries
 from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
 from scripts.game_data.il2cpp.rgctx_symbols import ContextSymbols
 from scripts.game_data.memorypack import scalar_param_native as scalar
 from scripts.game_data.memorypack.list_formatter_base_context import validate_list_formatter_base_context
 from scripts.game_data.memorypack.new_list_reference_sources import validate_capacity_constructor_context
 from scripts.game_data.memorypack.patrol_source_models import value32_empty_events
 from scripts.game_data.memorypack.pointer_param import owned
 from scripts.game_data.memorypack.skill_root_prefix_sources import bind_typed_read,data_pair_clear_zero
 from scripts.game_data.memorypack.skill_shared_sequence_sources import _fast_barrier
 from scripts.game_data.levelscript_two_routes_native import _window
 base=image.pe.image_base;ctx=NativeReferenceContext(image);md=image.metadata;entries=GenericEntries(image)
 state_list='System.Collections.Generic.List`1<'+NPC_STATE+'>'
 need('exact-owned-NPC-state-field',ctx.field(NPC+'::'+NPC_STATE_FIELD)[1]==state_list)
 need('exact-NPC-state-value-parent',ctx.parent(NPC_STATE)=='System.ValueType')
 transfer,=[r for r in parent_proof['fieldTransfers']if r['field']==NPC_STATE_FIELD]
 need('exact-NPC-state-packable-target',transfer['target']==base+fact['readPackable']['entryRva'])
 usage=derive_typed_usage_context(image,int(transfer['contextLoad']['va'],16)-base,label='npcStateMontage.parent')
 bind_typed_read(image,usage,method_name='ReadPackable',argument=state_list,kind=21,reference=True)
 pointer=image.instantiations.resolve(usage['methodSpec'][2]).arguments[0].type_pointer_va
 carrier=ContextSymbols(image).type(pointer);need('npc-state-list-carrier',carrier['name']==state_list)
 element,=carrier['classArguments'];raw=bytes.fromhex(element['rawHex'])
 need('npc-state-value-record',(raw[10:12],int.from_bytes(raw[:8],'little'))==(b'\x11\x80',ctx.index.types[NPC_STATE].index))
 td=ctx.index.types['MemoryPack.Formatters.ListFormatter`1']
 method,=[m for m in md.methods_for(td)if md.string(m.name_index)=='Deserialize']
 registration=entries.resolve(method.index,[NPC_STATE],[])
 need('npc-state-closed-registration',[a['raw_type_record_hex'].upper()for a in registration['classInstantiation']['arguments']]==[raw.hex().upper()])
 source=owned(image,registration['pointer']);context=ContextSymbols(image).context(td.index)
 fail_cb=lambda k,e,a:scalar.need('npcStateMontage',k,e,a)
 validate_list_formatter_base_context(image,context,entries,fail=fail_cb)
 list_td=ctx.index.types['System.Collections.Generic.List`1'];list_context=ContextSymbols(image).context(list_td.index)
 validate_capacity_constructor_context(image,context,list_context,entries,fail=fail_cb)
 _vtable(image,td.index,5,method.index,'npcStateMontage')
 slots={r['relativeSlot']:r for r in context['entries']}
 events=value32_empty_events(image,source['pointer']-base,scalar.reader_offsets(image,'npcStateMontage'),allow_ready_flag=True)
 symbols={k:v for k,v in events['symbols'].items()if k!='providerClass'}
 clear_registration=entries.resolve(slots[2]['methodSpec'][0],[NPC_STATE],[])
 need('npc-state-clear-target',clear_registration['pointer']==symbols['clear'])
 clear_entry=symbols['clear'];clear_prefix=image.pe.bytes_at_va(clear_entry,19)
 need('npc-state-clear-JLE',clear_prefix[17:18]==b'\x7e')
 clear_return=clear_entry+19+int.from_bytes(clear_prefix[18:19],'little',signed=True)
 clear=data_pair_clear_zero([(clear_entry,clear_prefix),(clear_return,image.pe.bytes_at_va(clear_return,1))],clear_entry)
 clear_windows=[_window(image,clear_entry,clear_entry+19,'selected closed Clear prefix'),
  _window(image,clear_return,clear_return+1,'selected zero-size Clear return')]
 barrier,barrier_proof,_=_fast_barrier(image,symbols['barrier'])
 provider_usage=derive_typed_usage_context(image,events['providerSite']-base,label='npcStateMontage.provider')
 need('npc-state-provider-owner',(provider_usage['tag'],provider_usage['typeName'])==(1,'MemoryPack.MemoryPackFormatterProvider'))
 static=[f for f in md.fields_for(list_td)if ctx.field_attributes(f.type_index)&16 and not ctx.field_attributes(f.type_index)&64]
 need('npc-state-sole-static-array',len(static)==1)
 empty_raw=image.pe.bytes_at_va(ctx.type_pointer(static[0].type_index),16)
 own_list,=next(r for r in list_context['entries']if r['relativeSlot']==0)['type']['classArguments']
 need('npc-state-empty-array',empty_raw[10:12]==b'\x1d\x00'and int.from_bytes(empty_raw[:8],'little')==own_list['typePointerVa'])
 return json.loads(json.dumps(dict(schema=NPC_STATE_SCHEMA,status='validated-conditional-null-empty-value-list',
  nativeInputs=dict(pins),fieldName=NPC_STATE_FIELD,closedListType=state_list,elementType=NPC_STATE,
  elementValueType=True,countLimit=0,allowedCounts=[-1,0],elementGrammarAdmitted=False,positiveCountsAdmitted=False,
  typedRequest=usage,callTargetRva=transfer['target']-base,registration=registration,sourceWindows=source['windows'],
  programs=[events],clearRegistration=clear_registration,clearWindows=clear_windows,clearProgram=clear,
  barrier=barrier,barrierProof=barrier_proof,providerUsage=provider_usage)))


def compose_npc_empty_state_montage_plan(plan,component,pins):
 state_list='System.Collections.Generic.List`1<'+NPC_STATE+'>'
 need('npc-state-component-inputs',component.get('schema')==NPC_STATE_SCHEMA and component.get('nativeInputs')==pins
  and component.get('status')=='validated-conditional-null-empty-value-list'
  and component.get('fieldName')==NPC_STATE_FIELD and component.get('closedListType')==state_list
  and component.get('countLimit')==0 and component.get('allowedCounts')==[-1,0]
  and component.get('elementGrammarAdmitted')is False and component.get('positiveCountsAdmitted')is False)
 result=copy.deepcopy(plan);field,=[r for r in result['root']if r['name']==NPC_STATE_FIELD]
 need('npc-state-previous-null-only-field',field.get('type')==state_list and field.get('wire')=='items'
  and field.get('countLimit')==-1 and field.get('element')=={'wire':'unproved'})
 field.update(countLimit=0,emptyValueListSourceSchema=NPC_STATE_SCHEMA)
 return result
