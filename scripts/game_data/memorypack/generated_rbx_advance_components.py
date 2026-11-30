"""Finite RBX capture/actual Advance and complete Vector3 or Quaternion transfer.

Pairs ``generated_rbx_advance_capture_sources`` (Reader in RBX, byref output in
RSI, wrapper reloaded into RDI) with the independently proved actual Advance
helper, the exact field stores of the captured XMM6/EBP bits into the owned
Original, the nominal Vector3/Quaternion layout, the named
``direct-base-holder-setter`` and all four caller frames. Raw widths come from
the selected instructions; the managed layout only names the result.
"""
import json
from scripts.game_data.memorypack import generated_rbx_advance_capture_sources as capture
from scripts.game_data.memorypack.generated_called_advance_components import verify_advance
from scripts.game_data.memorypack.generated_inline_record_components import _owned_setter_trace

LABEL='generatedRbxAdvanceComponents'
KINDS={'value12:UnityEngine.Vector3':dict(mode='buffered-called-advance-value12',width=12,type='UnityEngine.Vector3',axes='xyz',
        stores=[(0,8),(8,4)],wire='unity-vector3-raw12',homes=('rbp',)),
       'value16:UnityEngine.Quaternion':dict(mode='buffered-called-advance-quaternion16',width=16,type='UnityEngine.Quaternion',axes='xyzw',
        stores=[(0,16)],wire='unity-quaternion-raw16',homes=())}


def need(key,condition):
    if not condition:raise ValueError(LABEL+'.'+key)


def norm(value):return json.loads(json.dumps(value))


def _compile_member(owner,scope,read,pins):
    index=read['memberIndex'];kind=read['kind'];macro=read.get('inlineSourceProgram',{});advance=read.get('inlineAdvanceSource',{})
    need('finite-own-current-event',kind in KINDS and type(index)is int and 0<=index<len(scope.get('events',[]))
        and owner.get('sourceScope')==scope and owner.get('nativeInputs')==scope.get('nativeInputs')==pins
        and owner.get('orderedSourceReads',[])[index]==scope['events'][index]==read)
    spec=KINDS[kind];width=spec['width']
    need('literal-mode-and-width',read.get('mode')==spec['mode']and read.get('actualSourceProved')is True
        and read.get('wireBytes')==width and read.get('declaredType')==spec['type'])
    instruction,h=read['instruction'];base=macro['guardInstructionVa']-instruction;offsets=macro['readerOffsets']
    selected=scope.get('selectedProgram',[]);header=scope.get('headerProof',{})
    profile=(header.get('readerRegister'),header.get('outputRegister'))
    need('literal-RBX-guard-and-output',type(base)is int and base>=0 and bool(selected)and profile==('rbx','rsi')
        and bytes.fromhex(h)==bytes((131,123,offsets['bufferLength'],width)))
    regions=[(base+at,bytes.fromhex(raw))for at,raw in selected]
    replay=capture.program(regions,macro['guardInstructionVa'],offsets,reader='rbx',output='rsi',
        path_factory=lambda regions,entry:_owned_setter_trace(regions,entry,scope['codeWindows'],base))
    need('whole-literal-capture-and-actual-E8',norm(replay)==macro and macro.get('wireBytes')==width
        and macro.get('completeSourceBitsCaptured')is True and macro.get('managedLayoutUsedForWidth')is False)
    verify_advance(advance,macro,pins,base)
    rich=scope.get('richProgram',{});flows=[x for x in rich.get('sources',[])if x.get('memberIndex')==index]
    stores=[x for x in rich.get('fieldStores',[])if x.get('memberIndex')==index];setter=owner['setters'][index]
    need('complete-owned-source-to-field',rich.get('completeSelectedNormalProgram')is True and rich.get('selectedProgram')==selected
        and len(flows)==1 and flows[0].get('program')==macro and flows[0].get('actualAdvanceSource')==advance
        and flows[0].get('instruction')==read['instruction']and flows[0].get('mode')==read['mode']
        and [(x.get('sourceOffset'),x.get('storedBytes'))for x in stores]==spec['stores']
        and all(x.get('instruction')in selected for x in stores)
        and setter==scope.get('richSetters',[])[index]and setter.get('storedBytes')==width
        and setter.get('incomingValueStoredUnchanged')is True and setter.get('member',{}).get('declaredType')==read['declaredType']
        and setter.get('targetField')==owner['wrappedType']+'::'+read['fieldName'])
    from scripts.game_data.memorypack.generated_member_sources import _displacement,_store_encoding
    field=setter['fieldOffset']
    expected=([bytes.fromhex(_displacement('f20f1170',field)),_store_encoding('rax','rbp',field+8,4)]if width==12
        else[bytes.fromhex(_displacement('0f1170',field))])
    need('actual-captured-registers-reach-whole-field',all(bytes.fromhex(row['instruction'][1])==raw for row,raw in zip(stores,expected,strict=True)))
    paths=owner.get('programs',[]);positive=[p for p in paths if p.get('wrapperNull')is False]
    need('all-four-complete-caller-frames',len(paths)==4 and{(p.get('existing'),p.get('wrapperNull'))for p in paths}==
        {(False,False),(True,False),(False,True),(True,True)}and all(p.get('frame',{}).get('entryRspRestored')is True
        and p['frame'].get('allWin64IntegerNonvolatilesRestored')is True for p in paths))
    for path in positive:
        frame=path['frame'];homes=dict(frame.get('savedHomes',[]))
        need('captured-nonvolatiles-owned-by-frame',all(reg in homes for reg in spec['homes'])
            and 'xmm6'in frame.get('restoredVectorHomes',{}))
    value=scope.get('valueTypeSources',{}).get(str(index),{});layout=value.get('layout',{});flow=value.get('sourceProgram',{})
    need('own-current-nominal-layout-and-source',value.get('typeName')==spec['type']
        and value.get('actualSourceProved')is True and value.get('wireBytes')==width
        and value.get('resultAbi')=='inline-bits-to-owned-field'and value.get('advanceSource')==advance
        and layout.get('typeName')==spec['type']and layout.get('managedBytes')==width
        and layout.get('wireReadAdmitted')is False and layout.get('fields')==[[a,'float',16+4*i]for i,a in enumerate(spec['axes'])]
        and all(flow.get(k)==v for k,v in macro.items())and flow.get('sourceBytes')==macro['selectedBytes']
        and flow.get('storedBytes')==width and flow.get('fullValueBitsStoredUnchanged')is True and flow.get('fieldStoreProgram')==stores)
    program=setter.get('program',{})
    # The named setter is generated_vector_member_sources.base_vector_setter_program:
    # direct holder +0x10, owned null exit, whole hidden-pointer copy, normal frame.
    need('whole-direct-setter-frame',setter.get('profile')=='direct-base-holder-setter'and bool(program.get('selectedBytes'))
        and program.get('holderOffset')==16 and program.get('storedBytes')==width and program.get('sourceRegister')=='rdx'
        and program.get('destinationRegister')==('r8'if width==12 else'rax')
        and [tuple(x)for x in program.get('sourceSlices',[])]==spec['stores']
        and program.get('ownedNullExit',{}).get('terminal')=='CC'
        and program.get('completeSourceBitsStoredUnchanged')is True and program.get('normalFrameAndReturn')is True)
    raw=bytes.fromhex(setter.get('parameterTypeRecordHex',''))
    need('own-nominal-value-parameter',len(raw)==16 and raw[10:12]==bytes((17,128))
        and int.from_bytes(raw[:8],'little')==layout.get('typeDefinition'))
    return spec['wire']


def compile_member(owner,scope,read,pins):
    try:return _compile_member(owner,scope,read,pins)
    except(ValueError,KeyError,IndexError,TypeError)as error:
        from scripts.game_data.memorypack.corpus_gate import CensusGateError
        failure=CensusGateError(LABEL+'.field',source=owner.get('wrapperName','unknown')+'::Deserialize',
            expected='Exact RBX capture, independently owned actual Advance, nominal field/direct setter and all caller frames.',
            actual=dict(fieldName=read.get('fieldName'),memberIndex=read.get('memberIndex'),failedGate=str(error)[:600]))
        failure.diagnostic.update(validator=LABEL,nativeInputs=pins,sourceInstruction=read.get('instruction'))
        failure.args=(json.dumps(failure.diagnostic,ensure_ascii=False),);raise failure from error
