"""Authenticate the reviewed optimized pooled string reader on selected inputs.

Generated Beyond MemoryPack string members call one anonymous optimized reader.
The v3 contract proves it by its complete code windows and by name through the
metadata-registered ``RuntimeUniqueStringPool.GetString(Int32)`` it
tail-forwards to, the typed pool/interface usage cells and the empty-string
literal. The pool-class branch it selects is ``conditional``; the
``IStringPool`` dispatch branch is not admitted.

A ``pendingReview`` contract keeps the previous build's pins and rows for review
and raises :class:`ContractPendingReview` with its recorded reason; every
consumer then publishes nothing from it.
"""
from __future__ import annotations
from pathlib import Path
from scripts.common import check_installed_native_inputs,sha256_file_upper
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.il2cpp.native_image import open_native_image,read_reviewed_contract,native_validation_failure
from scripts.game_data.il2cpp.context import literal_record,unresolved_usage_index
from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context

CONTRACT_PATH=CONTRACTS_DIR/'memorypack_pooled_string_reader_native.json'
LABEL='memorypackPooledSourceHelper'


class ContractPendingReview(ValueError):
    """The reviewed equivalence no longer holds; its kept rows describe only the pinned build."""

    def __init__(self,block):
        self.reason=str(block['reason'])
        self.diagnostic={'failedCheck':'contractPendingReview','subject':LABEL,
                         'failedClaims':[str(c)[:160] for c in block.get('failedClaims',[])][:16]}
        super().__init__(f'{LABEL}.contract:pendingReview: {self.reason}')


def _contract():
    value,_=read_reviewed_contract(CONTRACT_PATH,schema='endfield.memorypack-pooled-string-reader-native.v3',label=LABEL)
    if value.get('status')=='pendingReview':
        block=value.get('pendingReview')
        if not isinstance(block,dict) or not isinstance(block.get('reason'),str) or not block['reason'].strip():
            raise ValueError(f'{LABEL}.contract:pendingReview-without-reason')
        raise ContractPendingReview(block)
    if value.get('status')!='exact-current-build':raise ValueError(f'{LABEL}.contract:unsupported-status')
    if (value.get('claim')!='MemoryPack.MemoryPackReader.ReadString'
            or value.get('lookupMethod',[0])[1:3]!=['Beyond.UniqueStringPool.RuntimeUniqueStringPool','GetString']
            or value.get('lookupMethod')[3]!=value.get('lookupRva')
            or value.get('poolType',{}).get('typeName')!='MemoryPack.MemoryPackReaderExtensions'
            or value.get('interfaceType',{}).get('typeName')!='Beyond.SparkBuffer.Runtime.IStringPool'
            or value['poolType'].get('usageCellRva')!=value['inlineSymbols'].get('pool')
            or type(value.get('emptyLiteralIndex')) is not int
            or set(value.get('nativeInputs',{}))!={'GameAssembly.dll','global-metadata.dat','UnityPlayer.dll'}
            or not value.get('codeWindows') or not value.get('instructions')
            or not isinstance(value.get('inlineSources'),list)
            or not isinstance(value.get('inlineSymbols'),dict)
            or set(value['inlineSymbols'])!={'pool','empty'}
            or any(type(v) is not int or not 0<v<1<<32 for v in value['inlineSymbols'].values())):
        raise ValueError(f'{LABEL}.contract:claim-or-program')
    return value


def _check_type_cell(image,row,key):
    actual=derive_typed_usage_context(image,row['instructionRva'],label=f'{LABEL}.{key}')
    for field in ('usageCellRva','typeIndex','typeName'):
        if actual.get(field)!=row[field]:raise ValueError(f'pooled-string:{key}:{field}={actual.get(field)!r}')


def _check_empty_literal(image,cell,index):
    section=image.metadata.sections['stringLiteral'];data=image.metadata.sections['stringLiteralData']
    got=unresolved_usage_index(image.pe.bytes_at_va(image.pe.image_base+cell,8),section.size//8,tag=5,source=LABEL,offset=cell)
    if got!=index:raise ValueError(f'pooled-string:empty-literal-index={got}')
    at=section.offset+index*8
    _,size=literal_record(image.metadata.buf[at:at+8],data.size,source=LABEL,offset=at)
    if size!=0:raise ValueError('pooled-string:empty-literal-not-empty')


def validate_on_image(image,target,inputs):
    """Prove the selected target is the reviewed pooled reader; it does not prove inline UTF8."""
    fact=_contract()
    if {k:v.upper() for k,v in fact['nativeInputs'].items()}!={k:v.upper() for k,v in inputs.items()}:
        raise ValueError('pooled-string:native-inputs:mismatched')
    if target!=image.pe.image_base+fact['targetRva']:raise ValueError(f'pooled-string:unproven-target={target:#x}')
    image.validate_method_row(fact['lookupMethod'])
    for key in ('poolType','interfaceType'):_check_type_cell(image,fact[key],key)
    _check_empty_literal(image,fact['inlineSymbols']['empty'],fact['emptyLiteralIndex'])
    image.check_windows(fact['codeWindows']);image.check_instruction_windows(fact['instructions'])
    return {'status':'validated','nativeInputs':fact['nativeInputs'],'sourceHelpers':[fact['targetRva']],
            'wireEncoding':'int32-pool-index','emptyIndex':-1,'nullIndex':-2,'evidenceBoundary':fact['evidenceBoundary']}


def check_unity_input(gameassembly,pins):
    unity=Path(gameassembly).parent/'UnityPlayer.dll'
    if not unity.is_file():return {'status':'missing','detail':'UnityPlayer.dll missing'}
    if sha256_file_upper(unity)!=pins['UnityPlayer.dll'].upper():
        return {'status':'mismatched','detail':'UnityPlayer.dll mismatched'}


def validate_current_native_contract(*,gameassembly:Path,metadata:Path,wrapper=None,field=None):
    try:
        fact=_contract();pins=fact['nativeInputs']
        gate=check_installed_native_inputs(pins['GameAssembly.dll'],pins['global-metadata.dat'],gameassembly=gameassembly,metadata=metadata)
        if gate.status!='validated':return {'status':gate.status,'detail':gate.detail}
        failed=check_unity_input(gate.gameassembly,pins)
        if failed:return failed
        image=open_native_image(gate.gameassembly,gate.metadata)
        result=validate_on_image(image,image.pe.image_base+fact['targetRva'],pins)
        if wrapper is not None or field is not None:
            from scripts.game_data.memorypack.pooled_inline_sources import validate
            result=validate(image,fact,wrapper,field)
        after=check_installed_native_inputs(pins['GameAssembly.dll'],pins['global-metadata.dat'],gameassembly=gate.gameassembly,metadata=gate.metadata)
        if after.status!='validated':return {'status':after.status,'detail':'native inputs changed during validation'}
        failed=check_unity_input(gate.gameassembly,pins)
        return failed or result
    except ContractPendingReview as error:
        return {**native_validation_failure(error,label=LABEL,source_path=CONTRACT_PATH),'status':'pendingReview'}
    except (ValueError,KeyError,IndexError,TypeError,OSError) as error:
        return native_validation_failure(error,label=LABEL,source_path=CONTRACT_PATH)
