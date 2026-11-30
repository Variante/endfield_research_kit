"""Exact RBX Reader captures with an independently owned Advance call.

Current codegen replaces the inline four Reader updates of a guarded raw value
read with a call to the generic Advance helper (``rcx`` = Reader, ``edx`` =
literal width). The wrapper is loaded through the byref output ``rsi`` into ``rdi``
between the enough-buffer compare and its short ``jge`` over the refill call.

Two literal profiles: twelve bytes captured as XMM6 (low eight) plus EBP (high
four), and sixteen bytes captured whole in XMM6. Every captured byte must be
preserved across the actual Advance, whose program is proved independently by
the caller; destination fields and the full caller frame remain separate gates.
"""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath

LABEL='generatedRbxAdvanceCapture'


def need(key,condition):
    if not condition:raise ValueError(LABEL+'.'+key)


def matches(at,offsets):
    """Byte peek used by the dispatcher: guard, wrapper load, short jge."""
    rem=offsets['bufferLength']
    return any(at(0,9)==bytes((0x83,0x7b,rem,width,0x48,0x8b,0x3e,0x7d,0x10))for width in(12,16))


def program(regions,entry,offsets,*,reader,output,path_factory=None):
    need('literal-reader-output-profile',(reader,output)==('rbx','rsi'))
    keys=('currentPtr','bufferLength','advancedCount','consumed')
    need('four-independent-small-offsets',set(offsets)>=set(keys)and
        len({offsets[k]for k in keys})==4 and all(type(offsets[k])is int and 0<=offsets[k]<128 for k in keys))
    need('callable-only-path-factory',path_factory is None or callable(path_factory))
    g=(BytesPath if path_factory is None else path_factory)(regions,entry)
    cur,rem=(bytes((offsets[k],)).hex()for k in keys[:2])
    g.take('837b'+rem);width=g.read(1)[0]
    need('two-literal-source-profiles',width in(12,16))
    wrapper=g.at;g.take('488b3e');g.branch('7d',True,1)
    pointer=g.at;g.take('488b43'+cur,'ba'+width.to_bytes(4,'little').hex(),'488bcb')
    low=g.at
    if width==12:
        g.take('f20f1030');high=g.at;g.take('8b6808')
        captured=[dict(register='xmm6',sourceOffset=0,bytes=8,loadInstructionVa=low,kind='sse'),
                  dict(register='rbp',sourceOffset=8,bytes=4,loadInstructionVa=high,kind='integer')]
    else:
        g.take('0f1030')
        captured=[dict(register='xmm6',sourceOffset=0,bytes=16,loadInstructionVa=low,kind='sse')]
    call=g.at;target=g.relative('e8')
    return dict(selectedBytes=g.seen,guardInstructionVa=entry,sourcePointerInstructionVa=pointer,
        sourcePointerRegister='rax',wireBytes=width,capturedSourceSlices=captured,
        wrapperLoad=dict(instructionVa=wrapper,register='rdi',outputRegister=output),
        remainingRegister=None,sourceLocalValues=[],readerOffsets={k:offsets[k]for k in keys},
        advanceCallInstructionVa=call,advanceTargetVa=target,actualReaderArgument='rbx',actualSignedCountArgument=width,
        independentAdvanceSourceRequired=True,completeSourceBitsCaptured=True,managedLayoutUsedForWidth=False,
        preservedCaptureRegistersRequired=[p['register']for p in captured],
        condition='Literal enough-buffer edge and exact disjoint raw captures. The independently proved actual Advance must preserve the named Win64 nonvolatile registers; every captured byte, destination field and full caller frame remains separately owned. No refill/short-buffer path is admitted.')
