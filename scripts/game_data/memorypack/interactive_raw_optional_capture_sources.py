"""Finite RDI/RSI raw Optional capture; nominal closed layout stays separate."""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath


def program(regions,entry,offsets,*,reader,output):
    def need(key,condition):
        if not condition:raise ValueError('interactiveRawOptionalCapture.'+key)
    need('literal-register-roles',(reader,output)==('rdi','rsi'))
    keys=('currentPtr','bufferLength','advancedCount','consumed')
    need('four-independent-small-fields',all(type(offsets.get(k))is int and 0<=offsets[k]<128 for k in keys)
        and len({offsets[k]for k in keys})==4)
    g=BytesPath(regions,entry);prefix=bytes(g.bytes.get(entry+i,0)for i in range(4))
    need('literal-two-or-eight-byte-guard',prefix[:3]==bytes((0x83,0x7f,offsets['bufferLength']))and prefix[3]in(2,8))
    width=prefix[3];w=bytes((width,)).hex();c,r,a,u=(bytes((offsets[k],)).hex()for k in keys)
    g.take(prefix.hex());wrapper=g.at;g.take('488b2e');g.branch('7d',True,1)
    pointer=g.at;g.take('488b5f'+c);load=g.at;g.take('488b1b'if width==8 else'0fb71b')
    remaining=g.at;g.take('448b77'+r,'4183c6'+bytes((-width&255,)).hex());g.branch('79',True,1)
    g.take('488347'+c+w,'8347'+a+w,'8347'+u+w,'448977'+r)
    return dict(selectedBytes=g.seen,guardInstructionVa=entry,sourcePointerInstructionVa=pointer,
        sourcePointerRegister='rbx',wireBytes=width,capturedSourceSlices=[dict(register='rbx',
            sourceOffset=0,bytes=width,loadInstructionVa=load,kind='integer')],
        wrapperLoad=dict(instructionVa=wrapper,register='rbp',outputRegister=output),
        remainingRegister='r14',remainingLoadInstructionVa=remaining,sourceLocalValues=[],
        readerOffsets={k:offsets[k]for k in keys},allFourReaderUpdatesProved=True,
        completeSourceBitsCaptured=True,managedLayoutUsedForWidth=False)


def called_advance_word_program(regions,entry,offsets):
    keys=('currentPtr','bufferLength','advancedCount','consumed')
    if(not set(keys)<=set(offsets)or len({offsets[k]for k in keys})!=4
            or any(type(offsets[k])is not int or not 0<=offsets[k]<128 for k in keys)):
        raise ValueError('interactiveRawOptionalCapture.four-distinct-Reader-offsets')
    g=BytesPath(regions,entry)
    g.take('48895c2408','57','4883ec20','8379'+bytes((offsets['bufferLength'],2)).hex(),'488bf9')
    g.branch('0f8c',False);pointer_va=g.at
    g.take('488b5f'+bytes((offsets['currentPtr'],)).hex(),'ba02000000','488bcf')
    capture=g.at;g.take('0fb71b');call=g.at;advance_va=g.relative('e8')
    g.take('0fb7c3','488b5c2430','4883c420','5f','c3')
    return dict(selectedBytes=g.seen,wireBytes=2,resultRegister='ax',sourcePointerInstructionVa=pointer_va,
        captureInstructionVa=capture,sourcePointerRegister='rbx',payloadRegister='rbx',
        advanceCallInstructionVa=call,advanceTargetVa=advance_va,actualSignedCountArgument=2,
        sourceSlices=[[0,2]],returnSlices=[[0,2]],rawBitsIncludingPaddingUnchanged=True,
        boolNormalizationClaimed=False,entryRspRestored=True,nonvolatileRegistersRestored=['rbx','rdi'],
        normalReturn=True,independentAdvanceSourceRequired=True,managedLayoutUsedForWidth=False)


def _called_raw_optional_body(image,pins,target,offsets,*,width):
    from scripts.game_data.memorypack import buff_ec_profiles_native as ec,unmanaged_qword_source as qword
    from scripts.game_data.memorypack.generated_called_advance_sources import derive as derive_advance
    base=image.pe.image_base;family,windows,_rows=ec.family(image,target-base)
    regions=[(base+w['startRva'],image.window_bytes(w))for w in windows]
    encoded_regions=[[w['startRva'],image.window_bytes(w).hex().upper()]for w in windows]
    if width==8 and image.pe.bytes_at_va(target,10)==bytes.fromhex('48895c24084889742410'):
        parsed=qword.inline_qword_program(regions,target,offsets)
        return dict(targetRva=target-base,family=family,codeWindows=windows,sourceRegions=encoded_regions,
            program=parsed,completeBufferedProgram=True,entryRspRestored=True,nonvolatilesRestored=True)
    parsed=qword.called_advance_qword_program(regions,target,offsets)if width==8 else called_advance_word_program(regions,target,offsets)
    adv=derive_advance(image,pins,target=parsed['advanceTargetVa'],offsets=offsets)
    if(adv.get('completeAdvanceProgramProved')is not True or adv.get('allFourReaderUpdatesProved')is not True
            or adv['programs'][0].get('preservedCapturedRegister')!='rbx'):
        raise ValueError('interactiveRawOptionalCapture.advance-proof')
    return dict(targetRva=target-base,family=family,codeWindows=windows,sourceRegions=encoded_regions,
        program=parsed,advanceSource=adv,completeBufferedProgram=True,entryRspRestored=True,nonvolatilesRestored=True)


def derive_called_source(image,pins,*,context,source_target,layout):
    import json,struct
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.context import method_parameter_owner
    from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context,validate_typed_usage_context
    from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
    from scripts.game_data.memorypack import interactive_value_layouts as layouts,scalar_param_native as scalar
    from scripts.game_data.memorypack.skill_root_prefix_sources import bind_typed_read
    def need(key,condition):
        if not condition:raise ValueError('interactiveRawOptionalCapture.'+key)
    _publication_gate(image,pins);base=image.pe.image_base;ctx=NativeReferenceContext(image);md=image.metadata
    name=context.get('fullTypeName','');raw_optionals={layouts.OPTIONAL+t+'>':spec[1]for t,spec in layouts.RAW.items()}
    need('supported-nominal',name in raw_optionals);width=raw_optionals[name]
    usage=derive_typed_usage_context(image,context['instructionRva'],label='interactiveRawOptionalCapture')
    validate_typed_usage_context(image,usage,label='interactiveRawOptionalCapture.actualCaller')
    binding=bind_typed_read(image,usage,method_name='ReadUnmanaged',argument=name,kind=21)
    need('same-context',usage['methodSpec']==context['methodSpec']and usage['instructionHex']==context['instructionHex']
        and context.get('register')=='rdx'and context.get('typeKind')==21)
    carrier=bytes.fromhex(layout.get('nominal',{}).get('carrier',{}).get('rawHex',''))
    raw=image.pe.bytes_at_va(binding['argumentPointer'],16)
    need('carrier',layout.get('nativeInputs')==pins and layout.get('typeName')==name
        and layout.get('managedBytes')==width and layout.get('referenceLaneOffsets')==[]
        and layout.get('wireGrammarAdmitted')is False and layout.get('openGenericOffsetsUsed')is False
        and raw.hex().upper()==context['argumentRawHex'].upper()and len(carrier)==16
        and raw[10:12]==carrier[10:12]==bytes((21,128))and raw[:8]==carrier[:8])
    method=md.methods[usage['methodSpec'][0]];section=md.sections['genericContainers']
    at=section.offset+method.generic_container_index*16
    need('mvar-method',method.generic_container_index>=0 and section.offset<=at<=section.offset+section.size-16
        and not method.flags&16 and method.parameter_count==0 and usage['methodSpec'][1]==-1)
    owner,count,is_method,start=struct.unpack_from('<iiii',md.buf,at)
    identity=method_parameter_owner(md.buf,start,[m.generic_container_index for m in md.methods],source='interactiveRawOptionalCapture')
    returned=image.pe.bytes_at_va(ctx.type_pointer(method.return_type),16)
    need('mvar-return',(owner,count,is_method)==(method.index,1,1)and identity['methodIndex']==method.index
        and identity['ordinal']==0 and returned[10:12]==bytes((30,0))and int.from_bytes(returned[:8],'little')==start)
    offsets=scalar.reader_offsets(image,'interactiveRawOptionalCapture')
    actual=_called_raw_optional_body(image,pins,source_target,offsets,width=width)
    _publication_gate(image,pins)
    return json.loads(json.dumps(dict(schema='endfield.interactive-raw-optional-unmanaged-source.v1',status='validated',
        nativeInputs=pins,typeName=name,wireBytes=width,resultRegister='rax'if width==8 else'ax',
        readerMethodDefinition=method.index,targetRva=source_target-base,completeBufferedProgram=True,
        entryRspRestored=True,nonvolatilesRestored=True,
        proof=dict(typedRequest=usage,typedBinding=binding,readerOffsets=offsets,argumentRawHex=raw.hex().upper(),
            returnTypeRawHex=returned.hex().upper(),genericParameterOwner=identity,pointerAliasInferred=False,
            actualSource=actual))))
