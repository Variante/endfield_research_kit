"""Own normalized enum/reference dictionary count and exact selected loop.

Only the independently registered Int32Enum/reference body is replayed here.
The original closed enum/dictionary requests, callback selection, helper
contexts and element grammars are separate native composition requirements.
"""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath


def need(check,condition):
    if not condition:raise ValueError('levelwideDictionaryPrograms.'+check)


def enum_dictionary_current(regions,entry,offsets,*,count,same_comparer=True):
    """Current codegen: KeyValuePairFormatter<Int32Enum,object>.Deserialize is
    inlined into the loop with keyProvider + keyDispatch and valueProvider +
    direct slot-5 virtual call."""
    need('bounded-literal-count-and-comparer',type(count)is int and -1<=count<=3 and type(same_comparer)is bool)
    o={k:bytes((offsets[k],)).hex()for k in ('currentPtr','bufferLength','advancedCount','consumed','totalLength')}
    g=BytesPath(regions,entry);symbols={};cells={};callbacks=[];value_callbacks=[];adds=[]
    def call(name):
        target=g.relative('e8');need('same-actual-helper-'+name,name not in symbols or symbols[name]==target)
        symbols[name]=target
    def cell(name,prefix):
        target=g.relative(prefix);need('same-actual-cell-'+name,name not in cells or cells[name]==target)
        cells[name]=target
    g.take('4c89442418','53','56','57','4154','4155','4156','4157','4883ec40','4533ff','498bd9',
        '837a'+o['bufferLength']+'04','4d8bf0','488bfa','4489bc2488000000','4c8be9','4c897c2420')
    g.branch('7d',True,1)
    g.take('488b47'+o['currentPtr'],'4c6320','8b77'+o['bufferLength'],'83c6fc');g.branch('79',True,1)
    g.take('488347'+o['currentPtr']+'04','8347'+o['advancedCount']+'04','8347'+o['consumed']+'04',
        '8977'+o['bufferLength'],'486347'+o['consumed'],'488b4f'+o['totalLength'],'482bc8','493bcc')
    g.branch('0f8c',False);g.take('4183fcff','0f95c0','84c0');g.branch('0f84',count==-1)
    if count==-1:
        g.take('498bce','4d893e');call('barrier')
        g.take('4883c440','415f','415e','415d','415c','5f','5e','5b','c3')
    else:
        g.take('4889ac2480000000','4d393e');g.branch('74',True,1)
        g.take('488b4b20','ba03000000','4d8b6d10','488b89c0000000');call('classResolve')
        g.take('488bc8');call('allocate');g.take('488be8','4885c0');g.branch('0f84',False)
        g.take('488b4b20','488b91c0000000','488b4a20','4c397920');g.branch('75',True,1)
        g.take('488b4320','488b88c0000000','488b7120','4585e4');g.branch('0f88',False);g.branch('7e',count==0,1)
        if count:
            g.take('488b4620','488b88c0000000','488b4108','4c397820');g.branch('75',True,1)
            g.take('488b4620','418bd4','488bcd','4c8b80c0000000','4d8b4008');call('initialize')
        g.take('488b4620','488b88c0000000','488b4910');call('defaultComparer')
        cell('imageBase','4c8d0d');g.take('4c3be8');g.branch('74',same_comparer,1)
        if not same_comparer:
            cell('collector','44393d');g.take('4c896d30');g.branch('74',True,1)
        cell('collector','44393d');g.take('49892e');g.branch('74',True,1)
        cell('providerClass','488b0d');g.take('4439b9e0000000');g.branch('75',True,1)
        g.take('488b4320','488b88c0000000','488b4930');call('keyProvider')
        g.take('488b4b20','488be8','488b89c0000000','488b4938');call('valueProvider')
        g.take('488bf0','4585e4');g.branch('0f8e',count==0)
        if count:
            g.take('6666660f1f840000000000')
            loop=g.at
            for index in range(count):
                need('same-owned-loop-head',g.at==loop)
                g.take('488b4b20','488b91c0000000','488b4a40','4883793800');g.branch('75',True,1)
                g.take('0f57c0','0f11442430','33c0','89842488000000','4889442420','4885ed');g.branch('0f84',False)
                g.take('4c8d8c2488000000','4c8bc7','488bd5')
                callbacks.append(g.at);call('keyDispatch')
                g.take('4885f6');g.branch('0f84',False)
                g.take('488b0e');call('prepare')
                g.take('4c8b0e','4c8d442420','488bd7','488bce','498b8190010000','4d8b8998010000')
                value_callbacks.append(g.at);g.take('ffd0')
                g.take('4d8b36','488b442420','448bac2488000000','4889442428','4d85f6');g.branch('0f84',False)
                g.take('488b4320','488b88c0000000','488b4148','4883782000');g.branch('75',True,1)
                g.take('488b4320','418bd5','4c8b442428','498bce','4c8b88c0000000','4d8b4948')
                adds.append(g.at);call('Add');g.take('4c8bb42490000000','41ffc7','453bfc')
                target=g.relative('0f8c');need('exact-owned-loop-backedge',target==loop)
                if index+1<count:g.at=target
        g.take('488bac2480000000','4883c440','415f','415e','415d','415c','5f','5e','5b','c3')
    return dict(selectedBytes=g.seen,countWitness=count,newDictionary=True,sameComparer=same_comparer,
        inlinedPair=True,symbols=symbols,cells=cells,keyValueCallbackSites=callbacks,
        valueCallbackSites=value_callbacks,AddCallSites=adds,
        headerBytes=4,keyOutputBytes=4,valueOutputBytes=8,countSlot=None,counter='r15d',
        keyBitsPassedToAdd=32,valueReferenceUnchanged=True,initiallyNullOutputRequired=True,
        entryRspRestored=True,normalReturn=True,closedPointerEquivalenceProved=False,
        frame=dict(entryRspDelta=-120,callShadow=[0,32],
            savedRbpHome=[8,16],keyOutputHome=[16,20],originalOutputPointerHome=[24,32],
            valueLocal=[-88,-80],valueCopyLocal=[-80,-72],
            pushedNonvolatiles=['rbx','rsi','rdi','r12','r13','r14','r15']),
        conditions=['Buffered valid count and disjoint nonwrapping Reader/output/storage.',
            'Actual selected dictionary callback equals this independently registered normalized source with original coherent closed contexts.',
            'Selected context/class/provider ready paths and collector disabled; exact normal helper ABI/effects and unchanged caller nonvolatiles.',
            'Own key/value callbacks, constructor class/context slots, inlined pair transfer and Add/Initialize/comparer are independently joined.'],
        wireGrammarAdmitted=False,callbackSelectionObserved=False)


def enum_key_dispatch(regions,entry,offsets,*,callback):
    """Own exact Int32Enum slot-5 dispatcher with second raw4 callback match."""
    need('literal-independent-callback-target',type(callback)is int and callback>0)
    o={k:bytes((offsets[k],)).hex()for k in ('currentPtr','bufferLength','advancedCount','consumed')}
    g=BytesPath(regions,entry)
    g.take('48895c2408','4889742410','57','4883ec20','488b0a','498bf1','498bd8','488bfa')
    prepare=g.relative('e8')
    g.take('488b07','4c8b9090010000','4c8b8898010000');first=g.relative('488d05');g.take('4c3bd0')
    g.branch('75',callback!=first,1);second=None
    if callback!=first:
        second=g.relative('488d05');g.take('4c3bd0')
        need('selected-callback-is-actual-second-raw4-target',callback==second);g.branch('74',True,1)
    g.take('837b'+o['bufferLength']+'04');g.branch('0f8c',False)
    g.take('488b43'+o['currentPtr'],'8b00','8906','8b7b'+o['bufferLength'],'83c7fc');g.branch('0f88',False)
    g.take('488343'+o['currentPtr']+'04','8343'+o['advancedCount']+'04','8343'+o['consumed']+'04','897b'+o['bufferLength'])
    g.take('488b5c2430','488b742438','4883c420','5f','c3')
    return dict(selectedBytes=g.seen,prepareTarget=prepare,firstComparedCallback=first,
        secondComparedCallback=second,selectedEnumCallback=callback,
        keyWireBytes=4,incomingKeyFormatter='RDX',incomingReader='R8',incomingKeyOutput='R9',
        callbackSlot=5,callbackSelectionObserved=False,wireGrammarAdmitted=False,
        entryRspRestored=True,normalReturn=True)


def enum_key_provider(regions,entry):
    """Own Int32Enum GetFormatter provider helper."""
    g=BytesPath(regions,entry)
    g.take('48895c2410','57','4883ec20','4883793800','488bf9');g.branch('0f84',False)
    type_class=g.relative('488b0d');g.take('488b5f38','83b9e000000000','488b1b');g.branch('0f84',False)
    g.take('33d2','488bcb');type_from_handle=g.relative('e8')
    provider_class=g.relative('488b0d');g.take('488bd8','83b9e000000000');g.branch('0f84',False)
    ready=g.relative('803d')+1;g.take('00');g.branch('0f84',False)
    need('same-provider-class',g.relative('488b0d')==provider_class);g.take('83b9e000000000');g.branch('0f84',False)
    g.take('488bcb');backend=g.relative('e8')
    g.take('488b4f38','ba01000000','488bd8');indexed=g.relative('e8')
    g.take('4885db');g.branch('0f84',False)
    g.take('488b0b','488bd0');assignable=g.relative('e8');g.take('84c0');g.branch('0f84',False)
    g.take('488bc3','488b5c2438','4883c420','5f','c3')
    return dict(selectedBytes=g.seen,typeClassCell=type_class,providerClassCell=provider_class,
        providerReadyCell=ready,symbols=dict(typeFromHandle=type_from_handle,backend=backend,
            indexed=indexed,assignable=assignable),
        typeofContextSlot=0,formatterContextSlot=1,entryRspRestored=True,normalReturn=True)


def enum_dictionary(regions,entry,offsets,*,count,same_comparer=True):
    need('bounded-literal-count-and-comparer',type(count)is int and -1<=count<=3 and type(same_comparer)is bool)
    probe=BytesPath(regions,entry)
    if probe.bytes.get(entry+6)==0x56:
        return enum_dictionary_current(regions,entry,offsets,count=count,same_comparer=same_comparer)
    o={k:bytes((offsets[k],)).hex()for k in ('currentPtr','bufferLength','advancedCount','consumed','totalLength')}
    g=BytesPath(regions,entry);symbols={};cells={};callbacks=[];adds=[]
    def call(name):
        target=g.relative('e8');need('same-actual-helper-'+name,name not in symbols or symbols[name]==target)
        symbols[name]=target
    def cell(name,prefix):
        target=g.relative(prefix);need('same-actual-cell-'+name,name not in cells or cells[name]==target)
        cells[name]=target
    g.take('4c89442418','53','55','57','4154','4155','4156','4157','4883ec50','33ff','498be9',
        '837a'+o['bufferLength']+'04','4d8be0','4c8bea','89bc2498000000','4c8bf1','48897c2438')
    g.branch('7d',True,1)
    g.take('498b45'+o['currentPtr'],'4c6338','44897c2430','418b5d'+o['bufferLength'],'83c3fc');g.branch('79',True,1)
    g.take('498345'+o['currentPtr']+'04','418345'+o['advancedCount']+'04','418345'+o['consumed']+'04',
        '41895d'+o['bufferLength'],'496345'+o['consumed'],'498b4d'+o['totalLength'],'482bc8','493bcf')
    g.branch('0f8c',False);g.take('4183ffff','0f95c0','84c0');g.branch('0f84',count==-1)
    if count==-1:
        g.take('498bcc','49893c24');call('barrier')
    else:
        g.take('4889b42490000000','49393c24');g.branch('74',True,1)
        g.take('488b4d20','ba03000000','4d8b7610','488b89c0000000');call('classResolve')
        g.take('488bc8');call('allocate');g.take('488bf0','4885c0');g.branch('0f84',False)
        g.take('488b4d20','488b91c0000000','488b4a20','48397920');g.branch('75',True,1)
        g.take('488b4520','488b88c0000000','488b5920','4585ff');g.branch('0f88',False);g.branch('7e',count==0,1)
        if count:
            g.take('488b4320','488b88c0000000','488b4108','48397820');g.branch('75',True,1)
            g.take('488b4320','418bd7','488bce','4c8b80c0000000','4d8b4008');call('initialize')
        g.take('488b4320','488b88c0000000','488b4910');call('defaultComparer')
        cell('imageBase','4c8d0d');g.take('4c3bf0');g.branch('74',same_comparer,1)
        if not same_comparer:
            cell('collector','393d');g.take('4c897630');g.branch('74',True,1)
        cell('collector','393d');g.take('49893424');g.branch('74',True,1)
        cell('providerClass','488b0d');g.take('39b9e0000000');g.branch('75',True,1)
        g.take('488b4520');cell('observedImmediate','488d35')
        # This literal is an implementation constant of this source program,
        # never a type/format or installed-build declaration.
        g.take('49bf65210b59c84216b2','488b88c0000000','4c8b6130','49397c2438');g.branch('0f85',True)
        cell('systemTypeClass','488b0d');g.take('498b5c2438','488b1b','39b9e0000000');g.branch('75',True,1)
        g.take('33d2','488bcb');call('typeFromHandle')
        cell('providerClass','488b0d');g.take('4c8bf0','39b9e0000000');g.branch('75',True,1)
        cell('providerReady','40383d');g.branch('0f85',True)
        cell('providerClass','488b0d');g.take('39b9e0000000');g.branch('75',True,1)
        g.take('498bce');call('providerBackend')
        g.take('498b4c2438','4c8bf8','488b4108','f6803801000001');g.branch('75',True,1)
        g.take('4d85ff');g.branch('0f84',False)
        g.take('498b0f','488bd0');call('assignable');g.take('84c0');g.branch('0f84',False)
        g.take('488b4520','488b88c0000000','488b4938');call('valueProvider')
        g.take('4c8be0','397c2430');g.branch('0f8e',count==0)
        loop=g.at
        for index in range(count):
            need('same-owned-loop-head',g.at==loop)
            g.take('488b4d20','488d442438','4c8d8c2498000000','4d8bc5','488b91c0000000','488b4a40',
                '498bd4','48894c2428','498bcf','4889442420')
            callbacks.append(g.at);call('keyValue')
            g.take('488b8424a0000000','8bb42498000000','4c8b742438','488b18','4885db');g.branch('0f84',False)
            g.take('488b4520','488b88c0000000','488b4148','4883782000');g.branch('75',True,1)
            g.take('488b4520','4d8bc6','8bd6','488bcb','4c8b88c0000000','4d8b4948')
            adds.append(g.at);call('Add');g.take('ffc7','3b7c2430')
            target=g.relative('0f8c');need('exact-owned-loop-backedge',target==loop)
            if index+1<count:g.at=target
        g.take('488bb42490000000')
    g.take('4883c450','415f','415e','415d','415c','5f','5d','5b','c3')
    return dict(selectedBytes=g.seen,countWitness=count,newDictionary=True,sameComparer=same_comparer,
        symbols=symbols,cells=cells,keyValueCallbackSites=callbacks,AddCallSites=adds,
        headerBytes=4,keyOutputBytes=4,valueOutputBytes=8,countSlot=48,counter='edi',
        keyBitsPassedToAdd=32,valueReferenceUnchanged=True,initiallyNullOutputRequired=True,
        entryRspRestored=True,normalReturn=True,closedPointerEquivalenceProved=False,
        frame=dict(entryRspDelta=-136,callShadow=[0,32],stackCallArguments=[[32,40],[40,48]],
            savedRsiHome=[8,16],originalOutputPointerHome=[24,32],keyOutputHome=[16,20],valueLocal=[-80,-72],
            savedCountLocal=[-88,-84],pushedNonvolatiles=['rbx','rbp','rdi','r12','r13','r14','r15']),
        conditions=['Buffered valid count and disjoint nonwrapping Reader/output/storage.',
            'Actual selected dictionary callback equals this independently registered normalized source with original coherent closed contexts.',
            'Selected context/class/provider ready paths and collector disabled; exact normal helper ABI/effects and unchanged caller nonvolatiles.',
            'Own key/value callbacks, constructor class/context slots, typed pair and Add/Initialize/comparer are independently joined.'],
        wireGrammarAdmitted=False,callbackSelectionObserved=False)


def enum_pair(regions,entry,offsets,*,callback):
    """Own exact pair helper; only a separately proved nominal raw4 callback."""
    need('literal-independent-callback-target',type(callback)is int and callback>0)
    o={k:bytes((offsets[k],)).hex()for k in ('currentPtr','bufferLength','advancedCount','consumed')}
    g=BytesPath(regions,entry)
    g.take('48895c2408','4889742410','48897c2418','4c89742420','4157','4883ec30',
        '488bf1','4d8bf9','488b4c2468','498bd8','488bfa','4883793800');g.branch('0f84',False)
    g.take('0f57c0','0f11442420','4c8b742460','33c0','418907','498906','4885f6');g.branch('0f84',False)
    g.take('488b0e');prepare=g.relative('e8')
    g.take('488b06','4c8b9090010000','4c8b8898010000');first=g.relative('488d05');g.take('4c3bd0')
    g.branch('75',callback!=first,1);second=None
    if callback!=first:
        second=g.relative('488d05');g.take('4c3bd0')
        need('selected-callback-is-actual-second-raw4-target',callback==second);g.branch('74',True,1)
    g.take('837b'+o['bufferLength']+'04');g.branch('0f8c',False)
    g.take('488b43'+o['currentPtr'],'8b00','418907','8b73'+o['bufferLength'],'83c6fc');g.branch('0f88',False)
    g.take('488343'+o['currentPtr']+'04','8343'+o['advancedCount']+'04','8343'+o['consumed']+'04','8973'+o['bufferLength'])
    g.take('4885ff');g.branch('74',False,1)
    g.take('b905000000','4d8bce','4c8bc3','488bd7');dispatch=g.relative('e8')
    g.take('488b5c2440','488b742448','488b7c2450','4c8b742458','4883c430','415f','c3')
    return dict(selectedBytes=g.seen,prepareTarget=prepare,valueDispatcher=dispatch,
        firstComparedCallback=first,secondComparedCallback=second,selectedEnumCallback=callback,
        keyOutputBytesZeroed=4,valueOutputBytesZeroed=8,keyWireBytes=4,valueWireBytes=None,
        incomingKeyFormatter='RCX',incomingValueFormatter='RDX',incomingReader='R8',incomingKeyOutput='R9',
        incomingValueOutput='entryRSP+40',incomingPairMethodInfo='entryRSP+48',sameReader=True,sameOutputs=True,
        valueSelector=5,valueFormatterRegister='rdx',valueReaderRegister='r8',valueOutputRegister='r9',
        callbackSelectionObserved=False,wireGrammarAdmitted=False,entryRspRestored=True,normalReturn=True,
        frame=dict(entryRspDelta=-56,callShadow=[0,32],zeroTemporary=[32,48],
            savedEntryHomes=dict(rbx=[8,16],rsi=[16,24],rdi=[24,32],r14=[32,40]),pushedNonvolatiles=['r15']))
