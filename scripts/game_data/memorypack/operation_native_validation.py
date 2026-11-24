"""Reuse successful native proofs inside one gated source scope or export run.

Inside an ``export.bat`` run (``scripts.export_run``) a validated selected
proof is shared for the rest of that run and dropped when it ends.

Payload decoders never enter this helper. Outside the private lexical scope,
validators execute directly. Entry and exit gates run with reuse suspended.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import hashlib
import inspect
import os
import pickle
from pathlib import Path,PurePath,PosixPath,WindowsPath,PurePosixPath,PureWindowsPath
import struct
import sys

from scripts.export_run import proof_key,run_proof
from scripts.game_data.levelscript_reader_inputs import SCHEMA as _READER_SCHEMA
from scripts.repo_paths import REPO_ROOT


_CURRENT=ContextVar('levelscript_operation_native_validation',default=None)
_READER_CALL=ContextVar('levelscript_owned_validator_reader_call',default=None)
_PATH_TYPES={Path,PurePath,PosixPath,WindowsPath,PurePosixPath,PureWindowsPath}


class _Uncacheable(ValueError):pass


def _argument(value,active=None):
    """Preserve literal types, float bits, container order and complete values."""
    kind=type(value)
    if kind in(None.__class__,bool,int,str,bytes):return kind,value
    if kind is float:return kind,struct.pack('!d',value)
    if kind in _PATH_TYPES:return kind,str(value)
    if kind not in(dict,list,tuple,set,frozenset):raise _Uncacheable('argument-type')
    active=set()if active is None else active
    if id(value)in active or len(active)>128:raise _Uncacheable('cyclic-or-deep-argument')
    active.add(id(value))
    try:
        if kind is dict:return kind,tuple((_argument(k,active),_argument(v,active))for k,v in value.items())
        items=(_argument(v,active)for v in value)
        return kind,frozenset(items)if kind in(set,frozenset)else tuple(items)
    finally:active.remove(id(value))


def _scope_path(scope,value):
    """Resolve one supplied path spelling once per scope, as its entry did."""
    key=os.fspath(value);found=scope.resolved.get(key)
    if found is None:found=scope.resolved[key]=Path(key).resolve()
    return found


def _selected_call(function,args,kwargs,scope):
    try:
        signature=inspect.signature(function);bound=signature.bind(*args,**kwargs).arguments
        supplied=dict(bound)
        for name,parameter in signature.parameters.items():
            if parameter.kind is inspect.Parameter.VAR_KEYWORD:supplied.update(bound.get(name,{}))
        ga=supplied.get('gameassembly');md=supplied.get('metadata',supplied.get('metadata_path'))
        root=supplied.get('game_root')
        if root is not None:
            root=_scope_path(scope,root)
            if(root.parent/'GameAssembly.dll',root/'il2cpp_data/Metadata/global-metadata.dat')!=scope.paths:return False
        if supplied.get('metadata_path')is not None and _scope_path(scope,supplied['metadata_path'])!=scope.paths[1]:return False
        if ga is not None or md is not None:
            return ga is not None and md is not None and(_scope_path(scope,ga),_scope_path(scope,md))==scope.paths
        return root is not None
    except(TypeError,ValueError,OSError):return False


def _proof_identity(audit,scope):
    """A reported foreign identity never becomes an operation cache entry."""
    pins=audit.get('nativeInputs')
    if pins is not None:
        if not isinstance(pins,dict)or not pins:return False
        if set(pins)<={'GameAssembly.dll','global-metadata.dat','UnityPlayer.dll'}:
            selected=pins
        elif set(pins)=={'gameAssembly','metadata'}and all(isinstance(v,dict)and set(v)=={'sha256'}for v in pins.values()):
            selected={name:pins[key]['sha256']for name,key in(('GameAssembly.dll','gameAssembly'),('global-metadata.dat','metadata'))}
        elif set(pins)=={'gameAssemblySha256','metadataSha256'}:
            selected={name:pins[key]for name,key in(('GameAssembly.dll','gameAssemblySha256'),('global-metadata.dat','metadataSha256'))}
        else:return False
        if not {'GameAssembly.dll','global-metadata.dat'}<=set(selected):return False
        if any(type(value)is not str or value.upper()!=scope.pins.get(name)for name,value in selected.items()):return False
    sources=audit.get('nativeSources')
    if sources is not None:
        try:
            if not isinstance(sources,dict)or set(sources)!={'GameAssembly.dll','global-metadata.dat'}:return False
            if tuple(_scope_path(scope,sources[name])for name in('GameAssembly.dll','global-metadata.dat'))!=scope.paths:return False
        except(TypeError,ValueError,OSError):return False
    return True


_PLAIN_ATOMS=frozenset((str,int,float,bool,bytes,type(None)))
_PLAIN_CONTAINERS=frozenset((dict,list,tuple,set,frozenset))


def _is_plain(value,depth=0):
    kind=type(value)
    if kind in _PLAIN_ATOMS:return True
    if kind not in _PLAIN_CONTAINERS or depth>200:return False
    if kind is dict:return all(_is_plain(k,depth+1)and _is_plain(v,depth+1)for k,v in value.items())
    return all(_is_plain(item,depth+1)for item in value)


class _Snapshot:
    """A private copy that hands out independent copies on demand.

    Plain builtin data is kept as pickle bytes: a load rebuilds the same
    values, order and internal aliasing as ``copy.deepcopy`` at C speed.
    Anything else keeps the deep-copied object and is deep-copied per use.
    """
    __slots__=('_blob','_value')

    def __init__(self,value):
        self._blob=None;self._value=None
        if _is_plain(value):
            try:self._blob=pickle.dumps(value,protocol=pickle.HIGHEST_PROTOCOL);return
            except Exception:self._blob=None
        self._value=copy.deepcopy(value)

    def copy(self):
        if self._blob is not None:return pickle.loads(self._blob)
        return copy.deepcopy(self._value)


class _ValidationScope:
    def __init__(self,gameassembly,metadata,native_inputs,reader_inputs=None):
        self.paths=Path(gameassembly).resolve(),Path(metadata).resolve();self.resolved={}
        self.pins={key:value.upper()for key,value in native_inputs.items()}
        self.cache={};self.calls=self.hits=self.misses=self.entries=self.bypasses=0;self.closed=False
        # Only the enclosing public operation supplies its freshly captured
        # entry identity. Unsupported private/test scopes keep fresh scans.
        valid=(type(reader_inputs)is dict and reader_inputs.get('schema')==_READER_SCHEMA
            and reader_inputs.get('scope')=='complete-raw-package-plus-external-reader-dependencies'
            and type(reader_inputs.get('files'))is list)
        self._reader_inputs=_Snapshot(reader_inputs)if valid else None
        self._reader_source_rows=None
        if valid:
            rows=reader_inputs['files']
            if all(type(row)is dict and type(row.get('path'))is str
                    and type(row.get('length'))is int and row['length']>=0
                    and type(row.get('sha256'))is str and len(row['sha256'])==64 for row in rows):
                # Rows are repository-relative; in-process lookups use the
                # running checkout's resolved absolute spelling.
                base=REPO_ROOT.resolve().as_posix().rstrip('/')+'/'
                selected={base+row['path']:(base+row['path'],row['length'],row['sha256'])for row in rows}
                if len(selected)==len(rows):self._reader_source_rows=selected
        self.reader_snapshot_copies=0
        self._reader_bytes={};self._reader_byte_size=0;self.reader_byte_hits=0

    def statistics(self):
        result=dict(calls=self.calls,hits=self.hits,misses=self.misses,entries=self.entries,
            bypasses=self.bypasses,closed=self.closed,entryExitBookendsPassed=False)
        if self.reader_snapshot_copies:
            result['readerSnapshotDelegation']=dict(copies=self.reader_snapshot_copies,
                freshOuterBookendsRequired=True,completedReceiptGranted=False)
        if self.reader_byte_hits:
            result['readerByteReuse']=dict(hits=self.reader_byte_hits,freshOuterBookendsRequired=True)
        return result

    def close(self):
        self.cache.clear();self._reader_bytes.clear();self._reader_byte_size=0
        self._reader_inputs=None;self._reader_source_rows=None;self.closed=True


@contextmanager
def _suspend_native_validation():
    token=_CURRENT.set(None)
    try:yield
    finally:_CURRENT.reset(token)


@contextmanager
def _native_validation_scope(*,gameassembly,metadata,native_inputs,reader_inputs=None):
    scope=_ValidationScope(gameassembly,metadata,native_inputs,reader_inputs);token=_CURRENT.set(scope)
    try:yield scope
    finally:
        scope.close();_CURRENT.reset(token)


def _invoke_selected(scope,function,args,kwargs):
    # The live parent frame is the authority for a direct validator snapshot.
    # A helper, recursive/direct/foreign call or copied context cannot borrow
    # it by merely inheriting a ContextVar or sharing the callable's code.
    invocation=[scope,getattr(function,'__code__',None),sys._getframe()]
    token=_READER_CALL.set(invocation)
    try:return function(*args,**kwargs)
    finally:
        _READER_CALL.reset(token)
        invocation.clear()  # do not retain a frame, arguments or code object


def _validate_with_reader_snapshot(function,*,reader_inputs,gameassembly,metadata):
    """Run a fresh native proof inside its owner's pending reader bookends.

    The owning operation must freshly enumerate/hash readers before this call
    and again before returning results. Only this validator's direct snapshot
    calls borrow that identity. No native result is reused between calls; in
    particular, an exit proof still evaluates the selected binaries anew.
    """
    with _native_validation_scope(gameassembly=gameassembly,metadata=metadata,
            native_inputs={},reader_inputs=reader_inputs) as scope:
        return _invoke_selected(scope,function,(),dict(gameassembly=gameassembly,metadata=metadata))


def _owned_reader_snapshot(fresh):
    """Delegate only a direct selected call; outer entry/exit always scan afresh."""
    invocation=_READER_CALL.get();scope=_CURRENT.get()
    if(type(invocation)is list and len(invocation)==3 and scope is invocation[0]
            and scope is not None and not scope.closed and scope._reader_inputs is not None):
        caller=sys._getframe(2)
        if caller.f_code is invocation[1] and caller.f_back is invocation[2]:
            scope.reader_snapshot_copies+=1
            return scope._reader_inputs.copy()
    return fresh()


def _owned_reader_source_inputs(paths):
    """Immutable declaration identities only inside a complete reader scope.

    A profile validator checks the actual bytes before publishing its selected
    native result. Private scopes without source bookends and foreign paths
    cannot reuse a declaration projection through this helper.
    """
    scope=_CURRENT.get()
    if scope is None or scope.closed or scope._reader_source_rows is None:return None
    try:
        selected=tuple(_scope_path(scope,path).as_posix()for path in paths)
        if not selected or len(set(selected))!=len(selected):return None
        return tuple(scope._reader_source_rows[path]for path in selected)
    except(KeyError,TypeError,ValueError,OSError):return None


def _read_reader_input(path):
    """Read a declaration once within its owner's complete reader bookends.

    Only enumerated inputs can be reused, after their bytes match the entry
    snapshot. Foreign paths and standalone calls always read current bytes.
    This caches no native proof and cannot outlive the outer exit checks.
    """
    path=Path(path);scope=_CURRENT.get()
    if scope is None or scope.closed or scope._reader_source_rows is None:return path.read_bytes()
    key=path.as_posix()
    if key not in scope._reader_source_rows:key=path.resolve().as_posix()
    expected=scope._reader_source_rows.get(key)
    if expected is None:return path.read_bytes()
    if key in scope._reader_bytes:
        scope.reader_byte_hits+=1
        return scope._reader_bytes[key]
    raw=path.read_bytes()
    actual=(len(raw),hashlib.sha256(raw).hexdigest().upper())
    if actual!=expected[1:]:
        raise ValueError(f'reader-input:entry-content-drift:{key}:expected={expected[1:]}:actual={actual}')
    if scope._reader_byte_size+len(raw)<=64*1024*1024:
        scope._reader_bytes[key]=raw;scope._reader_byte_size+=len(raw)
    return raw


def _shareable(result,scope):
    audit=result if isinstance(result,dict)else result[1]if type(result)is tuple and len(result)==2 and isinstance(result[1],dict)else None
    return isinstance(audit,dict)and audit.get('status')=='validated'and _proof_identity(audit,scope)and not scope.closed


def validate_native(function,*args,**kwargs):
    """Call a native validator; reuse only an exact successful selected call."""
    scope=_CURRENT.get()
    if scope is None or scope.closed:return function(*args,**kwargs)
    scope.calls+=1
    try:
        if not _selected_call(function,args,kwargs,scope):raise _Uncacheable('unselected-call')
        key=id(function),_argument(args),_argument(kwargs)
    except _Uncacheable:
        scope.bypasses+=1;return function(*args,**kwargs)
    cached=scope.cache.get(key)
    if cached is not None and cached[0]is function:
        scope.hits+=1;return cached[1].copy()
    scope.misses+=1
    # Inside one export.bat run the installed game is fixed and the reader
    # code is checked at the run's end, so a validated selected proof is
    # derived once per run and shared with every later step and process.
    result=run_proof('validate_native',
        proof_key(function.__module__,function.__qualname__,args,kwargs,scope.pins),
        lambda:_invoke_selected(scope,function,args,kwargs),
        keep=lambda value:_shareable(value,scope))
    # This is a pure-validator API; a call that changes its own arguments or
    # closes/replaces the lexical scope cannot publish a reusable result.
    try:unchanged=key==(id(function),_argument(args),_argument(kwargs))
    except _Uncacheable:unchanged=False
    if not unchanged or scope.closed or _CURRENT.get()is not scope:return result
    audit=result if isinstance(result,dict)else result[1]if type(result)is tuple and len(result)==2 and isinstance(result[1],dict)else None
    if not isinstance(audit,dict)or audit.get('status')!='validated'or not _proof_identity(audit,scope):return result
    try:stored=_Snapshot(result);returned=stored.copy()
    except Exception:
        scope.bypasses+=1;return result
    scope.cache[key]=function,stored;scope.entries+=1
    return returned
