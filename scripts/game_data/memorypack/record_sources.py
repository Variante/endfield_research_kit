"""Reviewed generated-record source calls and unchanged return/field transfers.

The caller authenticates the opened image and owns the wire grammar, selected
provider conditions and whole-source admission. These helpers never select a
game root or infer a serialized grammar from a field name.
"""
from __future__ import annotations

import re

from scripts.game_data.il2cpp import protocol
from scripts.game_data.il2cpp.body_claims import _writes_register
from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context
from scripts.game_data.il2cpp.reference_field_programs import preserved_argument


def normal_source_rows(rows):
    """Elide only a null failure ending in INT3 and explicitly bypassed by JNE."""
    omitted = set()
    for i in range(3,len(rows)-1):
        guard,branch,call,trap = rows[i-3:i+1]
        if (trap["text"] == "int3" and guard["text"] == "test rsi, rsi"
                and branch["text"] == f"jne {int(rows[i+1]['va'],16):#x}"
                and call["text"].startswith("call ")):
            omitted.update((i-1,i))
    return [row for i,row in enumerate(rows) if i not in omitted]


def typed_source_context(image, setup, *, field, method, argument):
    loads = [i for i,row in enumerate(setup) if bytes.fromhex(row["bytes"])[:3] == b"\x48\x8b\x15"]
    if len(loads) != 1 or any(_writes_register(row,"rdx") for row in setup[loads[0]+1:]):
        raise ValueError(f"recordSource.contextLoad:{field}:expected=one-unclobbered-RDX-load:actual={len(loads)}")
    context = derive_typed_usage_context(image,int(setup[loads[0]]["va"],16)-image.pe.image_base,label="recordSource")
    if (context.get("tag") != 6 or context.get("typeName") != "MemoryPack.MemoryPackReader"
            or context.get("methodName") != method or context.get("classArguments") != []
            or [protocol.canonical_type_name(arg) for arg in context.get("methodArguments",[])] != [protocol.canonical_type_name(argument)]):
        raise ValueError(f"recordSource.typedSource:{field}:expected={method}<{argument}>:actual={context}")
    declaration = image.metadata.methods[context["methodSpec"][0]]
    if declaration.parameter_count != 0 or declaration.flags & 16:
        raise ValueError(f"recordSource.readerABI:{field}:expected=instance/no-formal-arguments")
    return context


# Declared value types whose generated read is a plain unmanaged load. The
# recognizer proves the load width and cursor advance from the helper body.
PRIMITIVE_READS = {"int":"int32","System.Int32":"int32","float":"float","System.Single":"float",
                   "ulong":"uint64","System.UInt64":"uint64","long":"int64","System.Int64":"int64"}


# Register the generated base setter stores for each value kind.
SETTER_SOURCES = {"reference":"rdx","bool":"dl","int32":"edx","enum32":"edx","float":"xmm1",
                  "uint64":"rdx","int64":"rdx"}


def setter_store(image, setter, kind, *, holder_offset=16):
    """Prove one generated ``set___X__`` stores its argument unchanged into the original.

    Two whole-body shapes are admitted, decoded from the complete single
    unwind range: a guarded value store (``mov rax,[rcx+holder]``; null
    branch to the NRE helper; one store of the incoming argument; ``ret``)
    and a guarded reference store that writes RDX at the field offset and
    tail-jumps to the GC write barrier with the field address. Returns the
    original-object field offset and, for references, the barrier target.
    The barrier itself is recorded, not proved.
    """
    from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions
    base = image.pe.image_base
    entry = image.method_pointer_va(image.metadata.methods[setter[0]])
    if setter[3] != entry - base:
        raise ValueError(f"recordSource.setterPointer:{setter[2]}")
    ranges = [r["runtimeTriple"][:2] for r in image.unwind_index.family(entry-base)["ranges"]]
    if len(ranges) != 1 or ranges[0][0] != entry-base:
        raise ValueError(f"recordSource.setterFamily:{setter[2]}:ranges={len(ranges)}")
    start,end = ranges[0]
    rows = decode_string_source_instructions(image.mapper,image.pe.bytes_at_va(base+start,end-start),base+start)
    texts = [r["text"] for r in rows]
    source = SETTER_SOURCES.get(kind)
    if source is None:
        raise ValueError(f"recordSource.setterKind:{setter[2]}:{kind}")
    va = lambda i: int(rows[i]["va"],16)
    if texts[:1] == ["push rbx"]:
        return _instance_getter_setter_store(image, setter, kind, source, rows, holder_offset)
    if source == "xmm1" and texts[:4] == ["sub rsp, 0x38", "movaps [rsp+0x20], xmm6", "xor edx, edx", "movaps xmm6, xmm1"]:
        return _instance_getter_xmm_setter_store(image, setter, rows, holder_offset)
    if source == "rdx" and kind == "reference":
        if len(texts) == 10 and texts[:3] == ["sub rsp, 0x28",f"mov rcx, [rcx+{holder_offset:#x}]","test rcx, rcx"]:
            if (texts[3] == f"je {va(8):#x}" and texts[6] == "add rsp, 0x28" and texts[7].startswith("jmp 0x")
                    and texts[8].startswith("call 0x") and texts[9] == "int3"):
                store,address,jmp_row,call_row = texts[4],texts[5],texts[7],texts[8]
            elif (texts[3] == f"jne {va(6):#x}" and texts[4].startswith("call 0x") and texts[5] == "int3"
                    and texts[8] == "add rsp, 0x28" and texts[9].startswith("jmp 0x")):
                store,address,jmp_row,call_row = texts[6],texts[7],texts[9],texts[4]
            else:
                raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
        else:
            raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
        if not store.startswith("mov [rcx+") or not store.endswith("], rdx"):
            raise ValueError(f"recordSource.setterStore:{setter[2]}:{store}")
        offset = int(store[len("mov [rcx+"):-len("], rdx")],16)
        if address != f"add rcx, {offset:#x}":
            raise ValueError(f"recordSource.setterBarrierAddress:{setter[2]}:{address}")
        return {"fieldOffset":offset,"barrier":int(jmp_row.split()[1],16)-base,"nullFailure":int(call_row.split()[1],16)-base}
    if (len(texts) != 9 or texts[:3] != ["sub rsp, 0x28",f"mov rax, [rcx+{holder_offset:#x}]","test rax, rax"]
            or texts[3] != f"jne {va(6):#x}" or not texts[4].startswith("call 0x") or texts[5] != "int3"
            or texts[7:] != ["add rsp, 0x28","ret"]):
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    op = "movss" if source == "xmm1" else "mov"
    prefix,suffix = f"{op} [rax+",f"], {source}"
    if not texts[6].startswith(prefix) or not texts[6].endswith(suffix):
        raise ValueError(f"recordSource.setterStore:{setter[2]}:expected={op}..{source}:actual={texts[6]}")
    return {"fieldOffset":int(texts[6][len(prefix):-len(suffix)],16),"nullFailure":int(texts[4].split()[1],16)-base}


# Narrow registers a generated setter keeps its argument in across the
# instance-getter call (RBX family, saved by the ``push rbx`` prologue).
_RBX_PART = {"rdx":"rbx","edx":"ebx","dl":"bl"}


def instance_getter(image, entry_rva, holder_offset):
    """Prove a wrapper ``get___instance`` returns the typed view of its holder.

    Current codegen routes every generated setter through this getter instead
    of reading ``[this+holder]`` inline. Accepted body (one ``ret``): a fast
    path returning the cache ``[R+C]`` only after ``cmp [R+C], rax`` with
    ``rax = [R+holder]``; every store to ``[R+C]`` writes RAX (the IsInst result
    of the holder or zero) and every other memory write is a stack spill.
    Hence for a holder whose object is an instance of the wrapped type the
    result is that unchanged holder object. Evidence ``conditional`` on that
    type; the class cell is recorded, not proved to be the wrapped type.
    """
    from scripts.game_data.il2cpp.field_events import family_rows
    rows = family_rows(image, entry_rva)
    texts = [str(r["text"]) for r in rows]
    if texts.count("ret") != 1:
        raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:returns={texts.count('ret')}")
    reg = None
    for t in texts:
        if t.startswith("mov rax, [") and t.endswith(f"+{holder_offset:#x}]"):
            reg = t[len("mov rax, ["):-len(f"+{holder_offset:#x}]")]
            break
    if reg is None:
        raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:holder-load")
    compares = [t for t in texts if t.startswith(f"cmp qword [{reg}+") and t.endswith("], rax")]
    if len(compares) != 1:
        raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:cache-compare")
    cache = compares[0][len(f"cmp qword [{reg}+"):-len("], rax")]
    ret = texts.index("ret")
    loads = [i for i in range(ret) if texts[i].startswith("mov rax,") or texts[i].startswith("xor eax")]
    if not loads or texts[loads[-1]] != f"mov rax, [{reg}+{cache}]":
        raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:return-not-cache")
    for t in texts:
        if t.startswith("mov [") or t.startswith("mov qword [") or t.startswith("mov byte [rip"):
            target = t.split("[",1)[1].split("]",1)[0]
            if target == f"{reg}+{cache}":
                if not t.endswith("], rax"):
                    raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:cache-store:{t}")
            elif not (target.startswith("rsp") or target.startswith("rip")):
                raise ValueError(f"recordSource.instanceGetter:{entry_rva:#x}:foreign-store:{t}")
    return {"entryRva":entry_rva,"holderOffset":holder_offset,"cacheOffset":int(cache,16)}


def _instance_getter_setter_store(image, setter, kind, source, rows, holder_offset):
    """``push rbx``; keep the argument in RBX; ``this`` unchanged into the proved
    instance getter (RDX = null MethodInfo); null result reaches the NRE call;
    exactly one store of RBX at the field offset; ``ret`` or, for references,
    a tail ``jmp`` to the write barrier with RCX = field address."""
    base = image.pe.image_base
    texts = [str(r["text"]) for r in rows]
    va = {int(r["va"],16) if isinstance(r["va"],str) else r["va"]:i for i,r in enumerate(rows)}
    held = _RBX_PART.get(source)
    valid_moves = (f"mov {held}, {source}", "movzx ebx, dl") if source == "dl" else (f"mov {held}, {source}",)
    if (held is None or len(texts) < 6 or texts[:2] != ["push rbx","sub rsp, 0x20"]
            or texts[2] not in valid_moves or texts[3] != "xor edx, edx"
            or not texts[4].startswith("call 0x") or texts[5] != "test rax, rax"):
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    getter = instance_getter(image, int(texts[4].split()[1],16)-base, holder_offset)
    branch, target = texts[6].split()
    target = int(target,16)
    if branch == "jne" and texts[7].startswith("call 0x") and texts[8] == "int3" and va.get(target) == 9:
        null_failure, body = texts[7], texts[9:]
    elif branch == "je" and target in va and texts[va[target]].startswith("call 0x") and texts[va[target]+1:va[target]+2] == ["int3"]:
        null_failure, body = texts[va[target]], texts[7:va[target]]
    else:
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    if kind == "reference":
        if len(body) != 5 or not body[0].startswith("lea rcx, [rax+") or body[2:4] != ["add rsp, 0x20","pop rbx"] or not body[4].startswith("jmp 0x"):
            raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
        offset = body[0][len("lea rcx, [rax+"):-1]
        if body[1] != f"mov [rax+{offset}], rbx":
            raise ValueError(f"recordSource.setterStore:{setter[2]}:{body[1]}")
        return {"fieldOffset":int(offset,16),"barrier":int(body[4].split()[1],16)-base,
                "nullFailure":int(null_failure.split()[1],16)-base,"instanceGetter":getter}
    if len(body) != 4 or body[1:] != ["add rsp, 0x20","pop rbx","ret"] or not body[0].startswith("mov [rax+") or not body[0].endswith(f"], {held}"):
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    return {"fieldOffset":int(body[0][len("mov [rax+"):-len(f"], {held}")],16),
            "nullFailure":int(null_failure.split()[1],16)-base,"instanceGetter":getter}


def _instance_getter_xmm_setter_store(image, setter, rows, holder_offset):
    """Spill XMM6, hold XMM1 in XMM6 across the proved instance getter, store at field offset, restore XMM6."""
    base = image.pe.image_base
    texts = [str(r["text"]) for r in rows]
    va = {int(r["va"],16) if isinstance(r["va"],str) else r["va"]:i for i,r in enumerate(rows)}
    if (len(texts) < 7 or texts[:4] != ["sub rsp, 0x38", "movaps [rsp+0x20], xmm6", "xor edx, edx", "movaps xmm6, xmm1"]
            or not texts[4].startswith("call 0x") or texts[5] != "test rax, rax"):
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    getter = instance_getter(image, int(texts[4].split()[1],16)-base, holder_offset)
    branch, target = texts[6].split()
    target = int(target,16)
    if branch == "jne" and texts[7].startswith("call 0x") and texts[8] == "int3" and va.get(target) == 9:
        null_failure, body = texts[7], texts[9:]
    elif branch == "je" and target in va and texts[va[target]].startswith("call 0x") and texts[va[target]+1:va[target]+2] == ["int3"]:
        null_failure, body = texts[va[target]], texts[7:va[target]]
    else:
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    if (len(body) != 4 or body[1:] != ["movaps xmm6, [rsp+0x20]", "add rsp, 0x38", "ret"]
            or not body[0].startswith("movss [rax+") or not body[0].endswith("], xmm6")):
        raise ValueError(f"recordSource.setterShape:{setter[2]}:{texts}")
    return {"fieldOffset":int(body[0][len("movss [rax+"):-len("], xmm6")],16),
            "nullFailure":int(null_failure.split()[1],16)-base,"instanceGetter":getter}



def _setter_kind(member):
    """Map a wrapper member to the register class its generated setter stores."""
    if member.kind in ("string","list","object"):
        return "reference"
    if member.kind == "bool":
        return "bool"
    if member.kind == "enum":
        return "enum32"
    kind = PRIMITIVE_READS.get(protocol.canonical_type_name(member.declared_type))
    if kind is None:
        raise ValueError(f"recordSource.setterKind:{member.name}:{member.declared_type}")
    return kind


def contiguous_body_rows(image, wrapper_name):
    from scripts.game_data.il2cpp.type_data_initialization_instructions import decode_type_data_initialization_instructions
    body = image.body_index.body(wrapper_name,"Deserialize")
    spans = sorted({(body.pointer,body.pointer+body.size)}|{(p,p+s) for p,s in image.body_index.chained_fragments.get(body.pointer,())})
    end = body.pointer+body.size
    for a,b in spans:
        if a == end:
            end = b
    return body,spans,decode_type_data_initialization_instructions(image.mapper,image.pe.bytes_at_va(body.pointer,end-body.pointer),body.pointer)


def ordered_record(build, reviewed):
    from scripts.game_data.buff_frontiers_regenerate import _method_row
    from scripts.game_data.levelscript_family_regenerate import select_calls
    from scripts.game_data.levelscript_two_routes_native import _window
    from scripts.game_data.skill_custom_root_motion_regenerate import prove_primitive
    image = build.image
    base = image.pe.image_base
    wrapper = build.wrappers[reviewed["wrapperName"]]
    fields = [[m.name,protocol.canonical_type_name(m.declared_type)] for m in wrapper.members]
    expected = [[name,protocol.canonical_type_name(kind)] for name,kind in reviewed["fields"]]
    if wrapper.wrapped_type != reviewed["typeName"] or fields != expected:
        raise ValueError(f"recordSource.declarations:{reviewed['typeName']}")
    body,windows,rows = contiguous_body_rows(image,wrapper.name)
    setters = [_method_row(image,[0,m.declaring_wrapper,f"set___{m.name}__",0]) for m in wrapper.members]
    header,reads,writes,setups = select_calls(normal_source_rows(rows),len(fields),[base+s[3] for s in setters])
    plan = []
    for member,read,write,setter,setup in zip(wrapper.members,reads,writes,setters,setups,strict=True):
        target = int(read["text"].split()[1],16)
        proof = "ordered-source-call"
        if member.kind == "string":
            build.prove_pooled_string_target(target)
            proof = "signed-pool-index-helper"
        elif member.kind == "bool":
            prove_primitive(image,target,"bool-byte")
            proof = "buffered-byte-normalized-Boolean"
        elif protocol.canonical_type_name(member.declared_type) in PRIMITIVE_READS:
            kind = PRIMITIVE_READS[protocol.canonical_type_name(member.declared_type)]
            prove_primitive(image,target,kind)
            proof = f"little-endian-{kind}-load"
        context = None
        if member.kind in ("list","object","enum"):
            method = "ReadUnmanaged" if member.kind == "enum" else "ReadPackable" if member.kind == "list" or member.declared_type.startswith("System.Collections.Generic.Dictionary`2<") else "ReadValue"
            context = typed_source_context(image,setup,field=member.name,method=method,argument=member.declared_type)
        store = setter_store(image,setter,_setter_kind(member))
        plan.append({"field":member.name,"readRva":int(read["va"],16)-base,"targetRva":target-base,
                     "setter":setter,"transferRva":int(write["va"],16)-base,"proof":proof,"typedContext":context,
                     "storeOffset":store["fieldOffset"],"setterStore":store})
    return {"typeName":reviewed["typeName"],"wrapperName":wrapper.name,"fields":reviewed["fields"],
            "method":_method_row(image,[0,wrapper.name,"Deserialize",0]),
            "memberCountInstruction":[int(header["va"],16)-base,header["bytes"]],"orderedReads":plan,
            "codeWindows":[_window(image,start,end,"complete owned reader coverage") for start,end in windows]}


def return_field_source(image, rows, field, offset, *, value_register="rax"):
    """Prove preserved entry arguments and a guarded unchanged return store."""
    if value_register not in ("al","rax"):
        raise ValueError(f"recordSource.returnRegister:{field}:{value_register}")
    stores = [i for i,row in enumerate(rows) if row["text"] in (
        f"mov [r8+0x{offset:x}], {value_register}",f"mov [rcx+0x{offset:x}], {value_register}")]
    if len(stores) != 1:
        raise ValueError(f"recordSource.fieldStore:{field}:expected=1:actual={len(stores)}")
    store = stores[0]
    instance = rows[store]["text"].split("[",1)[1].split("+",1)[0]
    candidates = []
    for call in (store-6,store-7):
        if call < 0 or not rows[call]["text"].startswith("call 0x"):continue
        flow = rows[call+1:store]
        if len(flow) == 6 and flow[-1]["text"].startswith("cmp dword [rip"):
            flow = flow[:-1]
        if len(flow) != 5:continue
        wrapper = flow[0]["text"].split(" ",1)[-1].split(",",1)[0]
        expected = [f"test {wrapper}, {wrapper}",None,f"mov {instance}, [{wrapper}+0x10]",f"test {instance}, {instance}",None]
        if all(wanted is None or row["text"] == wanted for row,wanted in zip(flow,expected)):
            candidates.append((call,wrapper,flow))
    if len(candidates) != 1:
        raise ValueError(f"recordSource.returnTransfer:{field}:expected=one-complete-guarded-transfer:actual={len(candidates)}")
    call,wrapper,flow = candidates[0]
    reader,holder = (preserved_argument(rows[:call],register) for register in ("rcx","rdx"))
    setup = rows[max(0,call-6):call]
    moves = [i for i,row in enumerate(setup) if row["text"] == f"mov rcx, {reader}"]
    if (len(moves) != 1 or any(_writes_register(row,"rcx") for row in setup[moves[0]+1:])
            or not any(row["text"] == f"mov {wrapper}, [{holder}]" for row in setup)):
        raise ValueError(f"recordSource.entryArguments:{field}:reader={reader}:holder={holder}")
    for row in (flow[1],flow[4]):
        raw = bytes.fromhex(row["bytes"])
        if not (len(raw) == 2 and raw[0] == 0x74 or len(raw) == 6 and raw[:2] == b"\x0f\x84"):
            raise ValueError(f"recordSource.nullGuard:{field}:expected=JE:actual={raw.hex()}")
    return {"field":field,"fieldOffset":offset,"readerArgument":reader,"wrapperArgument":holder,
            "callRva":int(rows[call]["va"],16)-image.pe.image_base,
            "targetRva":int(rows[call]["text"].split()[1],16)-image.pe.image_base,
            "storeRva":int(rows[store]["va"],16)-image.pe.image_base}

def reference_field_source(image, rows, field, offset, *, pooled=False):
    result = return_field_source(image,rows,field,offset)
    if not pooled:
        call = next(i for i,row in enumerate(rows) if int(row["va"],16)-image.pe.image_base == result["callRva"])
        result["typedContext"] = typed_source_context(image,rows[max(0,call-4):call],field=field,
                                                    method="ReadPackable",argument="System.Collections.Generic.List`1<ulong>")
    return result


def prove_reference_setter_rows(rows, *, slot, field):
    """Prove the unchanged incoming reference store; barrier behavior is separate."""
    texts = [r['text'] for r in rows]
    if len(rows) != 10 or texts[:3] != ['sub rsp, 0x28',f'mov rcx, [rcx+0x{slot:x}]','test rcx, rcx']:
        raise ValueError('recordSource.referenceSetter:complete-program-differs')
    raw = bytes.fromhex(rows[3]['bytes'])
    if len(raw) == 2 and raw[0] == 0x74:
        body,tail,trap,end_trap = texts[4:7],rows[7],rows[8],texts[9]
        target_va = int(trap['va'],16)
    elif len(raw) == 2 and raw[0] == 0x75:
        body,tail,trap,end_trap = texts[6:9],rows[9],rows[4],texts[5]
        target_va = int(rows[6]['va'],16)
    else:
        raise ValueError('recordSource.referenceSetter:null-or-tail-branch-differs')
    if body != [f'mov [rcx+0x{field:x}], rdx',f'add rcx, 0x{field:x}','add rsp, 0x28'] or end_trap != 'int3':
        raise ValueError('recordSource.referenceSetter:complete-program-differs')
    if (int(rows[3]['va'],16)+2+int.from_bytes(raw[1:],'little',signed=True) != target_va
            or not tail['text'].startswith('jmp 0x') or not trap['text'].startswith('call 0x')):
        raise ValueError('recordSource.referenceSetter:null-or-tail-branch-differs')


def setter_reference_source(build, rows, member, *, list_argument=None):
    from scripts.game_data.il2cpp.reference_field_programs import _setter_metadata,reader_setup
    from scripts.game_data.il2cpp.type_data_initialization_instructions import decode_type_data_initialization_instructions
    from scripts.game_data.levelscript_two_routes_native import _window
    from scripts.game_data.buff_frontiers_regenerate import _method_row
    image=build.image;base=image.pe.image_base
    context,wrapper,field,target,offset,method=_setter_metadata(image,build.wrappers,member)
    expected_list = f"System.Collections.Generic.List`1<{list_argument}>" if list_argument is not None else None
    valid_kind = (member.kind == 'string' if list_argument is None else
                  member.kind == 'list' and protocol.canonical_type_name(member.declared_type) == protocol.canonical_type_name(expected_list))
    if not valid_kind or context.field(wrapper.name+'::__instance') != (wrapper.name,wrapper.wrapped_type,16):
        raise ValueError(f'recordSource.referenceSetter:{member.name}:typed-reference-holder-differs')
    pointer=image.method_pointer_va(method)
    calls=[i for i,row in enumerate(rows) if row['text']==f'call {pointer:#x}']
    if len(calls)!=1 or calls[0]<6:
        raise ValueError(f'recordSource.setterCall:{member.name}:expected=1:actual={len(calls)}')
    setter=calls[0];call=setter-6
    if not rows[call]['text'].startswith('call 0x'):
        raise ValueError(f'recordSource.setterReturn:{member.name}:missing-source-call')
    _,reader,holder,receiver=reader_setup(rows,rows[call])
    flow=rows[call+1:setter]
    guard=bytes.fromhex(flow[1]['bytes'])
    if ([row['text'] for row in flow] != [f'test {receiver}, {receiver}',flow[1]['text'],
            'xor r8d, r8d','mov rdx, rax',f'mov rcx, {receiver}']
            or not (len(guard)==2 and guard[0]==0x74 or len(guard)==6 and guard[:2]==b'\x0f\x84')):
        raise ValueError(f'recordSource.setterTransfer:{member.name}:unchanged-return-or-null-guard-differs')
    slot=context.field(wrapper.name+'::__instance')[2]
    body=image.body_index.body(wrapper.name,image.metadata.string(method.name_index))
    if body.pointer!=pointer or image.body_index.chained_fragments.get(pointer):
        raise ValueError(f'recordSource.referenceSetter:{member.name}:owned-body-differs')
    setter_rows=decode_type_data_initialization_instructions(image.mapper,image.pe.bytes_at_va(pointer,body.size),pointer)
    prove_reference_setter_rows(setter_rows,slot=slot,field=offset)
    result = {'field':member.name,'fieldOffset':offset,'readerArgument':reader,'wrapperArgument':holder,
              'callRva':int(rows[call]['va'],16)-base,'targetRva':int(rows[call]['text'].split()[1],16)-base,
              'setter':_method_row(image,[0,wrapper.name,image.metadata.string(method.name_index),0]),
              'setterCallRva':int(rows[setter]['va'],16)-base,
              'setterWindows':[_window(image,pointer,pointer+body.size,'complete reference setter; collector behavior is separate')]}
    if expected_list is not None:
        result['typedContext'] = typed_source_context(image,rows[max(0,call-4):call],field=member.name,method='ReadPackable',argument=expected_list)
    return result



def bounded_reference_record(build, reviewed):
    """Prove reviewed declarations/count and selected reference-return sources only."""
    from scripts.game_data.buff_frontiers_regenerate import _type_definition, _method_row
    from scripts.game_data.levelscript_two_routes_native import _window
    image = build.image
    wrapper = build.wrappers[reviewed["wrapperName"]]
    fields = [[m.name,protocol.canonical_type_name(m.declared_type)] for m in wrapper.members]
    expected = [[name,protocol.canonical_type_name(kind)] for name,kind in reviewed["fields"]]
    if wrapper.wrapped_type != reviewed["typeName"] or fields != expected:
        raise ValueError(f"recordSource.declarations:{reviewed['typeName']}")
    body,spans,rows = contiguous_body_rows(image,wrapper.name)
    headers = [row for row in rows if row["text"].startswith("cmp ") and row["text"].endswith(f", {len(fields):#x}") and len(bytes.fromhex(row["bytes"])) in (4,5)]
    if len(headers) != 1:
        raise ValueError(f"recordSource.memberCount:{reviewed['typeName']}:expected=1:actual={len(headers)}")
    offsets = protocol.runtime_type_field_offsets(image.metadata,image.pe,image.registration,_type_definition(image,wrapper.wrapped_type))
    holder_offsets = protocol.runtime_type_field_offsets(image.metadata,image.pe,image.registration,wrapper.type_definition)
    if holder_offsets.get("__instance") != 16:
        raise ValueError(f"recordSource.wrapperHolder:{wrapper.name}:expected=16:actual={holder_offsets.get('__instance')}")
    sources = []
    for field,kind in reviewed["sourceFields"]:
        if kind not in ("uint64-list","uint64-list-setter","pooled-string","pooled-string-setter"):
            raise ValueError(f"recordSource.sourceKind:{field}:{kind}")
        member = next(m for m in wrapper.members if m.name==field)
        if kind in ("pooled-string-setter","uint64-list-setter"):
            source = setter_reference_source(build,rows,member,list_argument="ulong" if kind=="uint64-list-setter" else None)
        else:
            source = reference_field_source(image,rows,field,offsets[field],pooled=kind=="pooled-string")
        if kind.startswith("pooled-string"):
            build.prove_pooled_string_target(image.pe.image_base+source["targetRva"])
        sources.append(source)
    lists = [source for source in sources if "typedContext" in source]
    if len({(source["targetRva"],source["typedContext"]["usageCellRva"]) for source in lists}) > 1:
        raise ValueError(f"recordSource.listSourceIdentity:{reviewed['typeName']}")
    return {"typeName":reviewed["typeName"],"wrapperName":wrapper.name,"fields":reviewed["fields"],"sourceFields":reviewed["sourceFields"],
                    "method":_method_row(image,[0,wrapper.name,"Deserialize",0]),
                    "memberCountInstruction":[int(headers[0]["va"],16)-image.pe.image_base,headers[0]["bytes"]],
                    "fieldSources":sources,"codeWindows":[_window(image,start,end,"complete owned reader coverage") for start,end in spans]}


_STORE = re.compile(r"mov \[(rax|rcx)\+(0x[0-9a-f]+)\], (\w+)")
_INLINE_WIDTH = {"rbx":8,"rax":8,"rdx":8,"r14d":4,"eax":4,"ebx":4}


def direct_store_record(image, body_pointer, body_size, *, member_count, null_failure, barrier, holder_offset=16):
    """Prove a fully inlined existing-wrapper ``Deserialize`` normal path.

    Some generated records do not call ``set___X__``: each member value is
    produced either by a source call (``call T`` leaving ``rax``/``eax``) or by
    an inline little-endian cursor load (``mov R, [rdi+0x50]``; ``mov V, [R]``;
    ``add qword [rdi+0x50], W``), then stored through the guarded original
    (``mov rbx, [rsi]``; null guard; ``mov H, [rbx+0x10]``; null guard;
    ``mov [H+OFF], V``). Reference stores must be followed by the exact
    ``add rcx, OFF``/``call barrier`` pair. Every guard must reach the
    ``null_failure`` thunk. Returns the selected header instruction and the
    ordered stores; the caller binds stores to declared members and offsets.
    This proves stores on the selected normal path only, not the cold
    (short-buffer, create, or member-count-mismatch) fallbacks.
    """
    from scripts.game_data.il2cpp.type_data_initialization_instructions import decode_type_data_initialization_instructions
    rows = decode_type_data_initialization_instructions(image.mapper,image.pe.bytes_at_va(body_pointer,body_size),body_pointer)
    texts = [r["text"] for r in rows]
    va = lambda i: int(rows[i]["va"],16)
    header = [i for i,t in enumerate(texts) if t == f"cmp bpl, {member_count:#x}"]
    if len(header) != 1:
        raise ValueError(f"recordSource.directHeader:expected=1:actual={len(header)}")
    ret = [i for i,t in enumerate(texts) if t == "ret"]
    if len(ret) != 1 or ret[0] < header[0]:
        raise ValueError("recordSource.directReturn")
    nre = {va(i) for i,t in enumerate(texts) if t == f"call {null_failure:#x}" and texts[i+1] == "int3"}
    if len(nre) != 1:
        raise ValueError("recordSource.directNullFailure")
    stores, pending, cursor, used = [], None, None, set()
    i = header[0]+2
    while i < ret[0]:
        t = texts[i]
        if t == "mov rcx, rdi" or t.startswith("mov rdx, [rip") or t == "mov rbx, [rsi]" or t.startswith("cmp dword [rdi+0x30]") \
                or t.startswith("mov [rsp+") or t.startswith("mov rbp, [rsi]") or t.startswith("mov r14, [rsp+"):
            i += 1;continue
        if t.startswith("jcc ") and int(t.split()[1],16) not in {va(j) for j in range(len(rows))}:
            i += 1;continue  # cold short-buffer fallback outside the main window
        m = re.fullmatch(r"mov (\w+), \[rdi\+0x50\]",t)
        if m:
            cursor = m[1];i += 1;continue
        m = re.fullmatch(r"mov (\w+), \[(\w+)\]",t)
        if m and cursor and m[2] == cursor:
            pending = dict(source="inline",register=m[1],loadRva=va(i)-image.pe.image_base,width=None)
            cursor = None;i += 1;continue
        m = re.fullmatch(r"add qword \[rdi\+0x50\], (0x[0-9a-f]+)",t)
        if m and pending and pending["source"] == "inline" and pending["width"] is None:
            width = int(m[1],16)
            if texts[i+1:i+4] != [f"add dword [rdi+0x40], {m[1]}",f"add dword [rdi+0x44], {m[1]}",texts[i+3]] \
                    or not texts[i+3].startswith("mov [rdi+0x30], "):
                raise ValueError(f"recordSource.directAdvance:{va(i):#x}")
            pending["width"] = width;i += 4;continue
        if t.startswith("mov ") and re.fullmatch(r"mov \w+, \[rdi\+0x30\]",t) or re.fullmatch(r"add \w+, -0x[0-9a-f]+",t):
            i += 1;continue
        if t.startswith("call 0x") and int(t.split()[1],16) != barrier:
            usage = None
            for j in range(i-1,max(i-4,header[0]),-1):
                if texts[j].startswith("mov rdx, [rip"):
                    usage = va(j)-image.pe.image_base
            pending = dict(source="call",register="rax",target=int(t.split()[1],16)-image.pe.image_base,
                           callRva=va(i)-image.pe.image_base,callBytes=rows[i]["bytes"],typedUsageRva=usage)
            i += 1;continue
        m = re.fullmatch(r"test (\w+), \1",t)
        if m:
            g = texts[i+1]
            if not g.startswith("j") or int(g.split()[1],16) not in nre:
                raise ValueError(f"recordSource.directGuard:{va(i):#x}")
            i += 2;continue
        if re.fullmatch(rf"mov (rax|rcx), \[(rbx|rbp)\+{holder_offset:#x}\]",t):
            i += 1;continue
        m = _STORE.fullmatch(t)
        if m:
            if pending is None:
                raise ValueError(f"recordSource.directSource:{va(i):#x}")
            register = m[3];offset = int(m[2],16)
            if pending["source"] == "inline" and (register != pending["register"] or pending["width"] != _INLINE_WIDTH.get(register)):
                raise ValueError(f"recordSource.directInline:{va(i):#x}")
            if pending["source"] == "call" and register not in ("rax","eax"):
                raise ValueError(f"recordSource.directCallValue:{va(i):#x}")
            reference = texts[i+1] == f"add rcx, {offset:#x}"
            if reference and (m[1] != "rcx" or register != "rax" or texts[i+2] != f"call {barrier:#x}"):
                raise ValueError(f"recordSource.directBarrier:{va(i):#x}")
            stores.append(dict(pending,storeRva=va(i)-image.pe.image_base,storeOffset=offset,storeRegister=register,
                               reference=reference))
            pending = None;i += 3 if reference else 1
            if len(stores) == member_count:
                break
            continue
        raise ValueError(f"recordSource.directInstruction:{va(i):#x}:{t}")
    epilogue = texts[i:ret[0]]
    if any(not re.fullmatch(r"mov (rbx|rbp|rsi|rdi|r14), \[rsp\+0x[0-9a-f]+\]|add rsp, 0x[0-9a-f]+|pop (rbx|rbp|rsi|rdi|r14)",t)
           for t in epilogue):
        raise ValueError(f"recordSource.directEpilogue:{epilogue!r}")
    if pending is not None or len(stores) != member_count:
        raise ValueError(f"recordSource.directMembers:expected={member_count}:actual={len(stores)}")
    return dict(header=[va(header[0])-image.pe.image_base,rows[header[0]]["bytes"]],stores=stores,
                returnRva=va(ret[0])-image.pe.image_base,rows=rows)
