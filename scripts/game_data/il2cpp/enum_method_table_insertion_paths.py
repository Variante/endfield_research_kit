"""Actual method-key table first-empty insertion and equal-key duplicate.

The selected initialized, adequately reserved, no-deleted-slot paths hash the
unchanged method/class-inst/method-inst key, use all three exact pointer
comparisons for a duplicate, and either publish the unchanged tag/key/triple
or retain the existing equal entry. The output records the same table,
selected slot, capacity end and literal inserted flag; all normal frame and
nonvolatile restoration is included. The selected source contains no calls.

The independently selected normalized pointer lookup uses the same actual
table storage, key offsets, hash inputs and multiplier. This establishes a
source relationship, not that arbitrary runtime input is the seeded key.
Reservation/resize/collision induction, full table history, descriptors and
interned-pointer identity, startup execution and actual provider/MethodInfo
callback selection remain unresolved. No enum wire grammar is admitted.
"""
import json

from scripts.game_data.il2cpp.formatter_value_paths import BytesPath

SCHEMA='endfield.enum-method-table-insertion-paths.v1'
LABEL='enumMethodTableInsertionPaths'


def need(check,condition):
    if not condition:raise ValueError(LABEL+'.'+check)


def program(regions,entry,*,duplicate=False):
    need('literal-insertion-path',type(duplicate)is bool);g=BytesPath(regions,entry)
    g.take('48895c2408','48896c2410','4889742418','57','4154','4155','4156','4157','4881ecb0000000',
        '498bf0','488bfa');marker=g.relative('803d')+1;g.take('00');g.branch('0f85',False)
    occupied=g.relative('488b1d');g.take('4883fbfe');g.branch('0f83',False)
    table=g.relative('488d0d');capacity=g.relative('4c8b25');g.take('4983fc04');g.branch('0f82',False)
    g.take('488d4301');threshold=g.relative('483b05');g.branch('0f87',False)
    g.take('4533d2','4d8d7424ff','488b5608','488b02','8b4848','488b4208','48c1e803','4803c8')
    g.take('4c69c9');prime=int.from_bytes(g.read(4),'little',signed=True);need('positive-polynomial-prime',0<prime<1<<31)
    g.take('488b4210','48c1e803','4c03c8','49c7c5ffffffff','4c8bc2')
    slots=g.relative('4c8b1d');sentinel=g.relative('488b2d');deleted=g.relative('4c8b3d')
    g.take('4d23ce','4b8d0449','413b2cc3');g.branch('0f84',not duplicate)
    compared=False
    if duplicate:
        g.take('4d85ff');g.branch('0f85',False)
        g.take('4b8d0c49','418b04cb','3906');g.branch('0f84',True)
        g.take('833e00');g.branch('75',False,1)
        g.take('498b54cb08','488b02','493900');g.branch('0f85',False)
        g.take('488b4208','49394008');g.branch('75',False,1)
        g.take('488b4210','49394010');g.branch('75',False,1)
        g.take('b001','84c0');g.branch('0f84',False)
        g.take('49c7c5ffffffff','4d3bcd');g.branch('0f84',False);g.jump('e9')
        need('same-table-existing-output',g.relative('488d05')==table)
        g.take('4889442420','4b8d0449','498d0cc3','48894c2428','4b8d0464','498d0cc3','48894c2430','32c0');g.jump('e9')
        compared=True
    else:
        g.take('85ed');g.branch('75',True,1)
        g.take('4983fdff');g.branch('75',False,1)
        g.take('4d8be9','488bc3','492bc7','48b9aaaaaaaaaaaaaa0a','483bc1');g.branch('0f83',False)
        g.take('4d85ff');g.branch('0f85',False)
        g.take('48ffc3');need('same-occupied-count-store',g.relative('48891d')==occupied)
        g.take('4a8d0c6d00000000','4903cd','8b06','418904cb','488b4608','498944cb08','488b4610','498944cb10')
        need('same-table-new-output',g.relative('488d05')==table)
        g.take('4889442420','4a8d046d00000000','4903c5');need('same-slots-new-output',g.relative('488b15')==slots)
        g.take('488d04c2','4889442428');need('same-capacity-new-output',g.relative('488b05')==capacity)
        g.take('488d0c40','488d04ca','4889442430','b001')
    g.take('0f10442420','0f1107','f20f104c2430','f20f114f10','884718','488bc7','4c8d9c24b0000000',
        '498b5b30','498b6b38','498b7340','498be3','415f','415e','415d','415c','5f','c3')
    return dict(selectedBytes=g.seen,duplicate=duplicate,markerCell=marker,markerByteMustBeZero=True,
        occupiedCountCell=occupied,tableAddress=table,capacityCell=capacity,capacityAtLeastFourRequired=True,
        capacityThresholdCell=threshold,capacityThresholdSufficientRequired=True,slotsCell=slots,
        sentinelCell=sentinel,sentinelMustBeNonzero=True,deletedCountCell=deleted,deletedCountMustBeZero=True,
        slotBytes=24,slotTagOffset=0,slotKeyOffset=8,slotTripleOffset=16,hashMethodPointeeDwordOffset=72,
        hashPointerShift=3,hashPrime=prime,hashPointerKeyOffsets=[8,16],comparedKeyQwordOffsets=[0,8,16]if compared else[],
        inputPairTagMustBeZero=True,everyDuplicateKeyPointerCompared=compared,
        unchangedIncomingTagKeyAndTriplePublished=not duplicate,equalExistingEntryNotOverwritten=duplicate,
        outputOffsets=dict(table=0,current=8,end=16,insertedByte=24),insertedFlag=0 if duplicate else 1,
        outputAndReturnAreOriginalRdx=True,opaqueCalls=0,entryRspRestored=True,
        nonvolatilesRestored=['rbx','rbp','rsi','rdi','r12','r13','r14','r15'],normalReturn=True,
        arbitraryProbeOrResizeAndWholeTableHistoryProved=False)


def program_current(regions,entry,*,duplicate=False):
    """Current codegen: same table, out-of-line key hash, separate empty/deleted key pairs.

    The key pair arrives in r12 and the output in the caller's rdx home slot.
    The first probe index is the opaque hash of the key pointer masked by
    capacity-1. The new path selects a nonzero empty tag equal to the probed
    slot tag and a zero deleted count; the duplicate path selects a probed
    slot whose tag differs from the empty tag, a zero deleted count, a zero
    incoming tag and all three key-pointee QWORDs equal.
    """
    need('literal-insertion-path',type(duplicate)is bool);g=BytesPath(regions,entry)
    g.take('48895c2408','48896c2418','4889742420','4889542410','57','4154','4155','4156','4157','4881ecb0000000','4d8be0')
    marker=g.relative('803d')+1;g.take('00');g.branch('74',True,1)
    table=g.relative('488d0d');occupied=g.relative('488b3d');g.take('4883fffe');g.branch('0f83',False)
    capacity=g.relative('4c8b35');g.take('4983fe04');g.branch('72',False,1)
    g.take('488d4701');threshold=g.relative('483b05');g.branch('0f86',True)
    g.take('4533ff','4d8d56ff','498b4c2408');hash_target=g.relative('e8')
    g.take('4c8bc8','4d23ca','49c7c3ffffffff','498b6c2408')
    slots=g.relative('4c8b15');empty_key=g.relative('488b35');empty_tag=g.relative('4c8b2d');deleted=g.relative('488b1d')
    g.take('660f1f440000','4b8d0c49','453b2cca');g.branch('75',duplicate,1)
    if duplicate:
        g.take('4885db');g.branch('74',True,1)
        g.take('4b8d0c49','418b04ca','41390424');g.branch('75',False,1)
        g.take('41833c2400');g.branch('0f85',False)
        g.take('498b4cca08','488b01','48394500');g.branch('75',False,1)
        g.take('488b4108','48394508');g.branch('75',False,1)
        g.take('488b4110','48394510');g.branch('75',False,1)
        g.take('b001');g.jump('eb',1);g.take('84c0');g.branch('75',True,1)
        g.take('49c7c3ffffffff','4d3bcb');g.branch('74',False,1)
        need('same-table-existing-output',g.relative('488d05')==table)
        g.take('4889442420','4b8d0449','498d0cc2','48894c2428','4b8d0476','498d0cc2','48894c2430','32c0');g.jump('eb',1)
    else:
        g.take('4585ed');g.branch('0f85',True)
        g.take('4983fbff','4d0f44d9','488bc7','482bc3','48baaaaaaaaaaaaaaa0a','483bc2');g.branch('0f83',False)
        g.take('4885db');g.branch('0f84',True)
        g.take('48ffc7');need('same-occupied-count-store',g.relative('48893d')==occupied)
        g.take('4b8d0c5b','418b0424','418904ca','498b442408','498944ca08','498b442410','498944ca10')
        need('same-table-new-output',g.relative('488d05')==table)
        g.take('4889442420','4b8d045b');need('same-slots-new-output',g.relative('488b15')==slots)
        g.take('488d04c2','4889442428');need('same-capacity-new-output',g.relative('488b05')==capacity)
        g.take('488d0c40','488d04ca','4889442430','b001')
    g.take('488b8c24e8000000','0f10442420','0f1101','f20f104c2430','f20f114910','884118','488bc1','4c8d9c24b0000000',
        '498b5b30','498b6b40','498b7348','498be3','415f','415e','415d','415c','5f','c3')
    return dict(selectedBytes=g.seen,codegen='current',duplicate=duplicate,markerCell=marker,markerByteMustBeNonzero=True,
        occupiedCountCell=occupied,tableAddress=table,capacityCell=capacity,capacityAtLeastFourRequired=True,
        capacityThresholdCell=threshold,capacityThresholdSufficientRequired=True,slotsCell=slots,
        emptyTagCell=empty_tag,emptyKeyPointerCell=empty_key,emptyTagMustBeNonzero=not duplicate,
        probedSlotTagMustDifferFromEmptyTag=duplicate,deletedCountCell=deleted,deletedCountMustBeZero=True,
        slotBytes=24,slotTagOffset=0,slotKeyOffset=8,slotTripleOffset=16,hashTarget=hash_target,
        hashArgument='unchanged incoming key pointer (pair +8)',hashResultOnlySelectsFirstProbe=True,
        comparedKeyQwordOffsets=[0,8,16]if duplicate else[],
        inputPairTagMustBeZero=duplicate,everyDuplicateKeyPointerCompared=duplicate,
        unchangedIncomingTagKeyAndTriplePublished=not duplicate,equalExistingEntryNotOverwritten=duplicate,
        outputOffsets=dict(table=0,current=8,end=16,insertedByte=24),insertedFlag=0 if duplicate else 1,
        outputAndReturnAreOriginalRdx=True,opaqueCalls=1,entryRspRestored=True,
        nonvolatilesRestored=['rbx','rbp','rsi','rdi','r12','r13','r14','r15'],normalReturn=True,
        arbitraryProbeOrResizeAndWholeTableHistoryProved=False)


def _programs(regions,target):
    try:return[program(regions,target,duplicate=flag)for flag in(False,True)]
    except ValueError as legacy:
        try:return[program_current(regions,target,duplicate=flag)for flag in(False,True)]
        except ValueError as current:raise ValueError(f'{legacy}; current: {current}')from current


def derive(image,pins,**arguments):
    from scripts.game_data.buff_formatter_windows_regenerate import _publication_gate
    from scripts.game_data.il2cpp.enum_method_table_seed_paths import derive as seed_source
    from scripts.game_data.il2cpp.enum_instantiation_seed_paths import _complete_family
    _publication_gate(image,pins);prior=seed_source(image,pins,**arguments)
    target=prior['proof']['selectedSeedProgram']['insertionTarget']
    body,rows,cfg,padding=_complete_family(image,target)
    programs=_programs(body['regions'],target)
    selection=prior['proof']['argumentSeedSource']['proof']['methodSelectionSource']['proof']['selectedNormalizedHit']
    need('same-insertion-and-normalized-selection-slots-and-capacity',all(
        p['slotsCell']==selection['slotsCell']and p['capacityCell']==selection['capacityCell']
        and p['slotBytes']==selection['slotBytes']and p['comparedKeyQwordOffsets']in([],selection['keyQwordOffsets'])for p in programs))
    # The exact selected lookup byte grammar independently checks the same
    # literal hash multiplier, pointee token offset and both pointer shifts.
    need('same-explicit-key-storage-layout',programs[0]['slotKeyOffset']==selection['slotKeyPointerOffset']
        and programs[0]['slotTripleOffset']==selection['slotValuePointerOffset'])
    if programs[0].get('codegen')=='current':
        # Both sides call one out-of-line hash; join the actual call targets.
        need('same-actual-insertion-and-selection-hash-function',all(p['hashTarget']==selection.get('hashTarget')for p in programs))
    else:
      multipliers=[int.from_bytes(bytes.fromhex(raw)[3:],'little',signed=True)for at,raw in selection['selectedBytes']
          if raw.startswith('4c69c9')and len(bytes.fromhex(raw))==7]
      need('same-actual-insertion-and-both-selection-hash-multipliers',len(multipliers)==2
          and all(p['hashPrime']==prime for p in programs for prime in multipliers))
    _publication_gate(image,pins)
    return json.loads(json.dumps(dict(schema=SCHEMA,status='proved-current-source-only',nativeInputs=pins,
        proof=dict(methodTableSeedSource=prior,insertionWindows=body['windows'],insertionCfg=cfg,
            insertionPadding=padding,selectedInsertionPrograms=programs),
        actualSelectedKeyTripleInsertionAndEqualKeyRetentionProved=True,initializedMethodKeyTableIdentityProved=False,
        concreteEnumCallbackSelected=False,wireGrammarAdmitted=False,wholeOwnerAdmitted=False,
        evidenceBoundary=dict(exact='Full current insertion byte partition/CFG and selected call-free first-empty/new and equal-pointer-key/duplicate transfers and output/full frames, joined to actual seed and pointer lookup.',
            conditional=__doc__,structuralOnly='Runtime generic method-key to native index-triple table.',
            unresolved=['reservation/resize/collision induction and complete initialized table history',
                'method descriptor and canonical instantiation pointer identity','actual provider/MethodInfo/callback selection',
                'startup execution and opaque aliases','wire/parent/EOF']))))
