"""Additional proofs for source families containing guarded RVA data tables.

The table partition and ordinary entry graph remain supplied by the maintained
IL2CPP parser. This component proves a current literal image-base definition
dominates each dispatch and cannot be overwritten on a path to that dispatch.
It proves framing and register roles, not formatter or child wire semantics.
"""
import json,re
from scripts.game_data.il2cpp.initializer_control import _ALIASES
from scripts.game_data.il2cpp.consumer_rva_switches import ordinary_entry_program
from scripts.game_data.il2cpp.prefetch_instruction import memory_prefetch_address

LABEL='generatedOwnedCode'

def need(k,condition,detail=None):
    if not condition:raise ValueError(LABEL+'.'+k+':'+str(detail)[:700])

def _reached(edges,entry,blocked=()):
    blocked=set(blocked);seen=set();pending=[entry]
    while pending:
        at=pending.pop()
        if at in seen or at in blocked:continue
        seen.add(at);pending.extend(edges.get(at,())-seen)
    return seen

def _r11_epilogue_restore(rows,by,at,register):
    """Prove `mov reg, [r11+disp]` sits inside `lea r11, [rsp+N] ... mov rsp, r11; pop*; ret/jmp`."""
    idx=next((i for i,r in enumerate(rows)if int(r['va'],16)==at),None)
    if idx is None:return False
    row=rows[idx];move=row.get('memoryOperation',{});a=move.get('address',{})
    if not(move.get('direction')=='load'and move.get('register')==register and move.get('memoryBytes')==8
            and a.get('base')=='r11'and a.get('index')is None and not a.get('ripRelative')
            and type(a.get('displacement'))is int and a['displacement']>=8 and a['displacement']%8==0):
        return False
    lea_ok=False
    for j in range(idx-1,max(-1,idx-8),-1):
        prev=rows[j];next_va=int(prev['va'],16)+len(bytes.fromhex(prev['bytes']))
        if next_va!=int(rows[j+1]['va'],16):break
        if re.fullmatch(r'lea r11, \[rsp\+0x[0-9a-f]+\]',prev['text']):lea_ok=True;break
        pm=prev.get('memoryOperation',{});pa=pm.get('address',{})
        if not(pm.get('direction')=='load'and pm.get('memoryBytes')==8 and pa.get('base')=='r11'and pm.get('register')!='r11'):break
    if not lea_ok:return False
    saw_rsp=False
    for j in range(idx+1,min(len(rows),idx+12)):
        cur=rows[j];prev_end=int(rows[j-1]['va'],16)+len(bytes.fromhex(rows[j-1]['bytes']))
        if int(cur['va'],16)!=prev_end:return False
        t=cur['text']
        if not saw_rsp:
            if t=='mov rsp, r11':saw_rsp=True;continue
            cm=cur.get('memoryOperation',{});ca=cm.get('address',{})
            if cm.get('direction')=='load'and cm.get('memoryBytes')==8 and ca.get('base')=='r11'and cm.get('register')!='r11':continue
            return False
        if t.startswith('pop '):continue
        if t=='ret'or t.startswith('jmp '):return True
        return False
    return False

def base_certificate(part,*,entry,image_base,post_dispatch_overwrite_registers=(),tail_exits=None):
    """Require guarded dispatch and actual nonvolatile image-base provenance."""
    need('explicit-post-dispatch-overwrite-domain',type(post_dispatch_overwrite_registers)is tuple and
        post_dispatch_overwrite_registers in((),('rbp',),('rbp','r14')))
    proof=ordinary_entry_program(part,entry=entry,tail_exits=tail_exits);graph=proof['fullGraph'];edges=graph['edges'];reachable=set(graph['reachableInstructions'])
    rows=part['rows'];by={int(r['va'],16):r for r in rows};certificates=[]
    all_dispatch_loads={t['load']for t in part['tables']}
    for register in sorted({t['baseRegister']for t in part['tables']}):
        # These registers have no implicit string/multiply instruction writes;
        # normal external Win64 callees preserve their incoming whole values.
        need('explicit-nonvolatile-image-base',register in('rbx','rbp','r12','r13','r14','r15'))
        targets={t['load']for t in part['tables']if t['baseRegister']==register}
        initializers=[];kills=[];uses=[];post_dispatch_writes=[];post_dispatch_uses=[]
        for at,row in by.items():
            text=row['text'];address=row.get('addressOperation',{});move=row.get('memoryOperation',{});op=row.get('integerOperation',{})
            destination=_ALIASES.get((row.get('write')or{}).get('register'),(row.get('write')or{}).get('register'))
            if address.get('destination')==register and address.get('absoluteAddress')==image_base:
                initializers.append(at);continue
            mentioned=any(_ALIASES.get(token,token)==register for token in re.findall(r'\b(?:r(?:1[0-5]|[89])(?:d|w|b)?|[re]?[abcd]x|[re]?(?:si|di|bp|sp)|[abcd][lh])\b',text))
            if not mentioned:continue
            if destination==register or text=='pop '+register:
                # Whole frame restores and the explicitly selected word-load
                # profiles remain distinct; neither may reach a dispatch.
                a=move.get('address',{})
                restore=(text=='pop '+register
                    or move.get('direction')=='load'and move.get('register')==register and
                        move.get('memoryBytes')==8 and a.get('base')=='rsp'and a.get('index')is None and not a.get('ripRelative')
                    or _r11_epilogue_restore(rows,by,at,register))
                word_load=register in post_dispatch_overwrite_registers and move.get('direction')=='load'and \
                    move.get('backingRegister')==register and move.get('registerBits')==32 and move.get('memoryBytes')==4
                if word_load and register=='r14':
                    # This profile retires the literal table base into one
                    # zero-extending buffered scalar load, never a clobber or
                    # a partial frame restore. Every computed dispatch in the
                    # full owned graph must be unreachable from this load.
                    word_load=bytes.fromhex(row['bytes'])==b'\x44\x8b\x30'and text=='mov r14d, [rax]'and \
                        move.get('register')=='r14d'and move.get('registerBitOffset')==0 and \
                        move.get('upperRegisterEffect')=='zero upper 32 bits'and move.get('writesFlags')is False and \
                        a.get('base')=='rax'and a.get('index')is None and a.get('displacement')==0 and not a.get('ripRelative')
                    if word_load:need('post-dispatch-word-load-cannot-reach-any-dispatch',
                        not _reached(edges,at)&all_dispatch_loads,row)
                need('only-whole-frame-base-restore-or-proved-post-dispatch-load',restore or word_load,row)
                if word_load:post_dispatch_writes.append(at)
                kills.append(at);continue
            a=move.get('address',{})
            saved=move.get('direction')=='store'and move.get('register')==register and move.get('memoryBytes')==8 and a.get('base')=='rsp'and a.get('index')is None
            memory_preserves=move.get('direction')in('load','store')and a.get('base')==register and(move.get('direction')=='store'or move.get('backingRegister')!=register)
            added=op.get('operation')=='add'and op.get('bits')==64 and op.get('source')==register and op.get('destination')!=register
            addressed=bool(address)and address.get('base')==register and address.get('destination')!=register
            atomic=row.get('lockedMemoryExchangeOperation',{})
            atomic_preserves=atomic.get('operation')in('cmpxchg','xadd','xchg')and atomic.get('sourceRegister')!=register and atomic.get('accumulatorRegister')!=register
            preserving=saved or memory_preserves or added or addressed or atomic_preserves or text=='push '+register or memory_prefetch_address(bytes.fromhex(row['bytes']))is not None
            post_dispatch_targets=all_dispatch_loads if register=='r14'else targets
            if not preserving and register in post_dispatch_overwrite_registers and not _reached(edges,at)&post_dispatch_targets:
                post_dispatch_uses.append(at);continue
            need('exact-base-preserving-use',preserving,row)
            uses.append(at)
        need('fresh-literal-image-base-load',bool(initializers),register)
        bypass=_reached(edges,entry,initializers)
        need('literal-image-base-dominates-every-load',not targets&bypass,(register,sorted(targets&bypass)))
        for at in kills:
            if at in reachable:
                after=set().union(*(_reached(edges,n)for n in edges[at]))if edges[at]else set()
                need('no-restored-base-reaches-dispatch',not after&targets,(register,at,sorted(after&targets)))
        certificate=dict(register=register,literalImageBaseLoads=sorted(initializers),dispatchLoads=sorted(targets),
            completeExplicitUses=sorted(uses),frameRestores=sorted(set(kills)-set(post_dispatch_writes)),dominanceProved=True,ordinaryWin64CalleesPreserveBaseRequired=True)
        if post_dispatch_writes:certificate['postDispatchWordLoads']=sorted(post_dispatch_writes)
        if post_dispatch_uses:certificate['postDispatchUsesCannotReachAnyDispatch']=sorted(post_dispatch_uses)
        certificates.append(certificate)
    return dict(status='code-table-base-proved',entry=entry,imageBase=image_base,certificates=certificates,
        ordinaryEntry=proof,allTableGuardsCannotBeBypassed=True,allDispatchBasesEqualSelectedImageBase=True,
        nativeBehaviorAdmitted=False,wireGrammarAdmitted=False)

def _json_value(value):
    def convert(item):
        if isinstance(item,set):return sorted(item)
        raise TypeError(type(item).__name__)
    return json.loads(json.dumps(value,default=convert))


def source_family(image,pins,*,entry_rva,tail_targets=()):
    """Keep the ordinary family unchanged; partition data only when required."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.memorypack import buff_ec_profiles_native as ec
    _publication_gate(image,pins);need('literal-current-entry',type(entry_rva)is int and entry_rva>0)
    try:family,windows,rows=ec.family(image,entry_rva)
    except(ValueError,IndexError):
        # A trailing table can resemble a truncated instruction. Retain its
        # complete owned windows and require the same guarded byte partition;
        # a decoder exception never supplies a code/data boundary itself.
        family,windows=ec.family_windows(image,entry_rva)
        proof=_derive_family(image,pins,entry_rva,family,windows,tail_targets=tail_targets)
        return family,windows,proof['rows'],proof
    if not any(row['text'].startswith('db ')for row in rows):
        _publication_gate(image,pins);return family,windows,rows,None
    proof=_derive_family(image,pins,entry_rva,family,windows,tail_targets=tail_targets)
    return family,windows,proof['rows'],proof


def derive(image,pins,*,entry_rva):
    """Partition only literal current full-unwind ranges, without invented gaps."""
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.memorypack import buff_ec_profiles_native as ec
    _publication_gate(image,pins);need('literal-current-entry',type(entry_rva)is int and entry_rva>0)
    family,windows=ec.family_windows(image,entry_rva)
    return _derive_family(image,pins,entry_rva,family,windows)


def _derive_family(image,pins,entry_rva,family,windows,*,tail_targets=()):
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.consumer_rva_switches import partition_consumer_rva_switches
    from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions
    _publication_gate(image,pins);base=image.pe.image_base
    need('literal-current-entry',type(entry_rva)is int and entry_rva>0)
    chunks=[]
    for part in sorted(family['ranges'],key=lambda p:p['runtimeTriple'][0]):
        a,z=part['runtimeTriple'][:2];raw=image.pe.bytes_at_va(base+a,z-a)
        if chunks and chunks[-1][0]+len(chunks[-1][1])==base+a:
            old,data=chunks.pop();chunks.append((old,data+raw))
        else:chunks.append((base+a,raw))
    rows=[];partitions=[];code_ranges=[]
    for start,raw in chunks:
        try:decoded=decode_string_source_instructions(image.mapper,raw,start)
        except(ValueError,IndexError):decoded=None
        if decoded is None or any(r['text'].startswith('db ')for r in decoded):
            part=partition_consumer_rva_switches(image.mapper,raw,entry=start,image_base=base,
                old_base_registers=('rbp','r12','r13','r14','r15'),destination_registers=('rax','rcx','rdx'),
                padding_forms=(b'\x90',b'\xcc',b'\x66\x90',b'\x0f\x1f\x00'),return_padding=True)
            partitions.append(dict(startRva=start-base,endRva=start-base+len(raw),partition=part))
            code_ranges.append(part['codeRange'])
            rows+=part['rows']
        else:
            rows+=decoded;code_ranges.append((start,start+len(raw)))
    need('at-least-one-exact-owned-data-partition',bool(partitions))
    need('remaining-code-completely-decoded',not any(r['text'].startswith('db ')for r in rows))
    from scripts.game_data.il2cpp.initializer_control import control_transfer
    need('explicit-bounded-direct-tail-domain',type(tail_targets)is tuple and len(tail_targets)<=2
        and len(set(tail_targets))==len(tail_targets)
        and all(type(target)is int and target>base for target in tail_targets))
    tails={}
    for row in rows:
        flow=control_transfer(row)
        if flow['kind']=='jump'and flow['target']in tail_targets:
            need('tail-outside-owned-code',not any(a<=flow['target']<z for a,z in code_ranges))
            tails[int(row['va'],16)]=dict(target=flow['target'])
    if len(chunks)==1:
        for selected in partitions:
            selected['baseCertificate']=base_certificate(selected['partition'],entry=base+selected['startRva'],
                image_base=base,post_dispatch_overwrite_registers=('rbp','r14'),tail_exits=tails)
    else:
        # Direct edges may cross unwind fragments. Check them in the exact
        # complete owned family; a fragment's entry is not a new entry ABI.
        tables=[table for selected in partitions for table in selected['partition']['tables']]
        jumps={}
        for selected in partitions:
            for at,targets in selected['partition']['computedJumpTargets'].items():
                need('one-family-dispatch-definition',at not in jumps);jumps[at]=targets
        whole=dict(rows=rows,codeRange=code_ranges[0],codeRanges=code_ranges,tables=tables,computedJumpTargets=jumps)
        certificate=base_certificate(whole,entry=base+entry_rva,image_base=base,
            post_dispatch_overwrite_registers=('rbp','r14'),tail_exits=tails)
        for selected in partitions:
            selected['baseCertificate']=certificate
    _publication_gate(image,pins)
    return _json_value(dict(status='current-owned-code-partition-proved',nativeInputs=pins,entryRva=entry_rva,
        family=family,codeWindows=windows,rows=rows,partitions=partitions,
        formatterSemanticsAdmitted=False,wireGrammarAdmitted=False))
