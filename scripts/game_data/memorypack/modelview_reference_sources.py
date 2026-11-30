"""Current owning reference-reader clone transfers; runtime lookup remains conditional."""
from scripts.game_data.il2cpp.formatter_value_paths import BytesPath


def read_value(regions,entry,s):
    g=BytesPath(regions,entry)
    if g.bytes.get(entry+1)==0x89 and g.bytes.get(entry+2)==0x5c:return read_value_current(regions,entry,s)
    g.take('48894c2408','53','55','56','57','4154','4155','4156','4157','4883ec68','488bda','488bf9','48837a3800');g.branch('0f84',False,4);g.take('48c78424c000000000000000');provider_class=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4);g.take('488b4338','488b28','48837d3800');g.branch('0f84',False,4);g.take('488b5d38','488b1b');g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4);g.take('4885db');g.branch('0f84',False,4);g.take('83b9e000000000');g.branch('0f84',False,4);g.take('b201','488bcb');g.call(s['classFromType']);g.take('4c8d6020');cache_cell=g.relative('488b1d');g.take('488b8b80000000');enter=g.relative('ff15');g.take('90','488b4340','483b4338');g.branch('0f84',False,4);g.take('4533ed','4c8b7348','49ffce','498bcc');g.call(s['hash']);g.take('488bf8','488b7368','448b7b50','4923fe','488d0c7f','443b3cce');g.branch('75',True,1);g.take('48837b3800');g.branch('0f87',False,4);g.take('488d047f','833cc600');g.branch('0f85',False,4);g.take('488b54c608','498bcc');g.call(s['compare']);g.take('85c0');g.branch('0f85',False,4);g.take('4883ffff');g.branch('0f84',False,4);g.take('488d0c7f','488d14ce','488b4348','488d0c40','488b4368','488d0cc8','483bd1');g.branch('0f84',False,4);g.take('488b4a10','488b4370','4c8b34c8','488b8b80000000');leave=g.relative('ff15');g.take('90','488bbc24b0000000');same_provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4);g.relative('803d');g.take('00');g.branch('0f84',False,4);second_provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4);g.take('498bce');g.call(s['backend']);g.take('488bd8','ba01000000','488b4d38');g.call(s['indexed']);g.take('4885db');g.branch('74',False,1);g.take('488bd0','488b0b');g.call(s['assignable']);g.take('84c0');g.branch('74',False,1);g.take('b905000000','4c8d8c24c0000000','4c8bc7','488bd3');g.call(s['dispatch']);g.take('488b8424c0000000','4883c468','415f','415e','415d','415c','5f','5e','5d','5b','c3')
    if provider_class!=same_provider or provider_class!=second_provider:raise ValueError('modelViewReference.provider-class-identity')
    return dict(selectedBytes=g.seen,providerClassCell=provider_class,cacheCell=cache_cell,enterCell=enter,leaveCell=leave,reader='incoming RCX saved entry home+8, restored after cache and forwarded R8',context='incoming RDX preserved RBX; actual ReadValue slot0 provider MethodInfo preserved RBP, slot1 formatter type selected by indexed context',output='zero64 local frame+192 forwarded R9 to actual selected slot5; same full output returned RAX',localFromEntryRsp=24,entryRspRestored=True,normalReturn=True,noDirectReaderAccess=True,condition='Ready coherent current inflated ReadValue/provider MethodInfos; initialized classes/cache and selected first scanned matching class-key entry with actual modeled branch conditions, normal compatible backend/indexed/predicate result and selector5 callback. Calls obey Win64 nonvolatile/frame ABI and preserve disjoint Reader/output storage. Global lock/cache/runtime/provider/default selection and side effects remain conditional; child formatter grammar is independently proved.')


def get_value(regions,entry,*,getter=None):
    g=BytesPath(regions,entry)
    if getter is None:g.take('488b4110','c3')
    else:
        g.take('33d2')
        if g.relative('e9')!=getter:raise ValueError('modelViewReference.getter-tail')
    return dict(selectedBytes=g.seen,normalReturnViaGetter=getter is not None,fullReferenceOutput=True,condition='Current owning reference wrapper and interface/GetValue ABI, stable compatible base16; direct holder load or exact tail to independently proved current cached getter with unchanged receiver RCX and zero explicit context RDX. Live factory/provider/cache/runtime outcomes remain conditional.')


def read_value_current(regions,entry,s):
    """Current-codegen ReadValue<object>: same modeled path as :func:`read_value`.

    The reader is kept in R15 (RBX saved at entry home+8), the frame is 0x70
    with the zeroed output at frame+200, the provider MethodInfo is in RSI and
    the class key in R13. The first probe selects the bucket whose stored hash
    word differs from the table's free marker, then scans as before; the
    selected entry's formatter object is in RBP for the backend call.
    """
    g=BytesPath(regions,entry)
    g.take('48895c2408','55','56','57','4154','4155','4156','4157','4883ec70','488bda','4c8bf9','48837a3800');g.branch('0f84',False,4)
    g.take('48c78424c800000000000000');provider_class=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4)
    g.take('488b4338','488b30','48837e3800');g.branch('0f84',False,4)
    g.take('488b5e38','488b1b');g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4)
    g.take('4885db');g.branch('0f84',False,4);g.take('83b9e000000000');g.branch('0f84',False,4)
    g.take('b201','488bcb');g.call(s['classFromType']);g.take('4c8d6820')
    cache_cell=g.relative('488b1d');g.take('488b8b80000000');enter=g.relative('ff15');g.take('90','488b4340','483b4338');g.branch('0f84',False,4)
    g.take('4533c0','4c898424b8000000','488b6b48','48ffcd','498bcd');g.call(s['hash'])
    g.take('488bf8','4c8b7368','448b6350','4823fd','488d0c7f','453b24ce');g.branch('75',True,1)
    g.take('48837b3800');g.branch('0f87',False,4);g.take('488d047f','41833cc600');g.branch('0f85',False,4)
    g.take('498b54c608','498bcd');g.call(s['compare']);g.take('85c0');g.branch('0f85',False,4)
    g.take('4883ffff');g.branch('0f84',False,4)
    g.take('488d0c7f','498d14ce','488b4348','488d0c40','488b4368','488d0cc8','483bd1');g.branch('0f84',False,4)
    g.take('488b4a10','488b4370','488b2cc8','488b8b80000000');leave=g.relative('ff15');g.take('90')
    same_provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4)
    g.relative('803d');g.take('00');g.branch('0f84',False,4)
    second_provider=g.relative('488b0d');g.take('83b9e000000000');g.branch('0f84',False,4)
    g.take('488bcd');g.call(s['backend'])
    g.take('488bd8','ba01000000','488b4e38');g.call(s['indexed'])
    g.take('4885db');g.branch('74',False,1);g.take('488bd0','488b0b');g.call(s['assignable']);g.take('84c0');g.branch('74',False,1)
    g.take('b905000000','4c8d8c24c8000000','4d8bc7','488bd3');g.call(s['dispatch'])
    g.take('488b8424c8000000','488b9c24b0000000','4883c470','415f','415e','415d','415c','5f','5e','5d','c3')
    if provider_class!=same_provider or provider_class!=second_provider:raise ValueError('modelViewReference.provider-class-identity')
    return dict(selectedBytes=g.seen,providerClassCell=provider_class,cacheCell=cache_cell,enterCell=enter,leaveCell=leave,reader='incoming RCX preserved R15 and forwarded R8',context='incoming RDX; actual ReadValue slot0 provider MethodInfo preserved RSI, slot1 formatter type selected by indexed context',output='zero64 local frame+200 forwarded R9 to actual selected slot5; same full output returned RAX',localFromEntryRsp=32,entryRspRestored=True,normalReturn=True,noDirectReaderAccess=True,codegen='current',condition='Ready coherent current inflated ReadValue/provider MethodInfos; initialized classes/cache and selected first scanned matching class-key entry with actual modeled branch conditions, normal compatible backend/indexed/predicate result and selector5 callback. Calls obey Win64 nonvolatile/frame ABI and preserve disjoint Reader/output storage. Global lock/cache/runtime/provider/default selection and side effects remain conditional; child formatter grammar is independently proved.')
