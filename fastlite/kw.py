from dataclasses import MISSING
from typing import Any,Union,Tuple,List,Iterable
from fastcore.utils import *
from apswutils.db import Database,Table,DEFAULT,ForeignKeysType,Default,Queryable,NotFoundError
from apsw import SQLError, Connection
from enum import Enum

__all__ = ['MissingPrimaryKey', 'opt_bool', 'database', 'SQLError', 'Connection', 'Database', 'Table', 'DEFAULT', 'Default', 'Queryable', 'NotFoundError', 'MISSING']

class MissingPrimaryKey(Exception): pass

opt_bool = Union[bool, Default, None]

def database(path, wal=True, flags=None)->Any:
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    conn_or_path = Connection(str(path), flags=flags) if flags else path
    db = Database(conn_or_path)
    if wal: db.enable_wal()
    return db

@patch
def xtra(self:Table, **kwargs):
    "Set `xtra_id`"
    self.xtra_id = kwargs

@patch
def get_last(self:Table,
    as_cls:bool=True, # Display as Row object
    legacy:bool=True # If True, use last_rowid. If False, use Table.result attribute
    ):
    if legacy:
        assert self.last_rowid is not None
        row = first(self.rows_where('_rowid_=?', (self.last_rowid,)))
        assert row, f"Couldn't find {self.last_rowid}"
    else:
        row = self.result[-1] if len(self.result) else {}
    if not row:
        self.last_pk = self.last_rowid = None
        return {}
    vals = [row.get(pk, self.last_rowid) for pk in self.pks]
    self.last_pk = vals[0] if len(vals)==1 else vals
    if as_cls and hasattr(self,'cls'): row = self.cls(**row)
    return row


@patch
def ids_and_rows_where(
    self:Table,
    where: Optional[str] = None, # SQL where fragment to use, for example ``id > ?``
    where_args: Optional[Union[Iterable, dict]] = None, # Parameters to use with that fragment
    order_by: Optional[str] = None, # Column or fragment of SQL to order by
    limit: Optional[int] = None, # Number of rows to limit to
    offset: Optional[int] = None, # SQL offset
    select: str = '*', # Comma-separated list of columns to select - defaults to ``*``
) -> Generator[Tuple[Any, Dict], None, None]:
    "Like `.rows_where()` but returns `(rowid, row)` pairs."
    select = "_rowid_ as __rid, " + select
    for row in self.rows_where(where, where_args, order_by, select, limit, offset):
        yield row.pop('__rid'), row

@patch
def get(self:Table, pk_values: list|tuple|str|int, as_cls:bool=True, xtra:dict|None=None, default:Any=UNSET)->Any:
    if not isinstance(pk_values, (list, tuple)): pk_values = [pk_values]
    pks = self.pks
    if len(pks)!=len(pk_values): raise NotFoundError(f"Need {len(pks)} pk")
    scope = xtra or getattr(self, 'xtra_id', {})
    where = [f"[{k}] = ?" for k in pks] + [f"[{k}] is ?" for k in scope]
    item = first(self.ids_and_rows_where(" and ".join(where), [*pk_values, *scope.values()]))
    if not item:
        if default is UNSET: raise NotFoundError()
        return default
    rid,row = item
    self.last_pk = pk_values[0] if len(pks)==1 else pk_values
    self.last_rowid = rid
    if as_cls and hasattr(self,'cls'): row = self.cls(**row)
    return row

@patch
def __getitem__(self:Table, pk_values): return self.get(pk_values)

def _merge_columns(args, key):
    "Keep APSW options separate from column keywords."
    args.pop('self')
    args[key] = {**(args[key] or {}), **args.pop('kwargs')}
    return args

@patch
def create(
    self:Table,
    columns: Dict[str, Any]=None, pk: Any=None, foreign_keys=None,
    column_order: List[str]|None=None, not_null: Iterable[str]|None=None, defaults: Dict[str, Any]|None=None,
    hash_id: str|None=None, hash_id_columns: Iterable[str]|None=None,
    extracts: Union[Dict[str, str], List[str], NoneType]=None,
    if_not_exists: bool = False, replace: bool = False, ignore: bool = False,
    transform: bool = False, strict: bool = False,
    **kwargs):
    return self._orig_create(**_merge_columns(locals(), 'columns'))

@patch
def transform(
    self:Table, *,
    types: dict|None=None, rename: dict|None=None, drop: Iterable|None=None, pk: Any|None=DEFAULT,
    not_null: Iterable[str]|None=None, defaults: Dict[str, Any]|None=None,
    drop_foreign_keys: Iterable[str]|None=None, add_foreign_keys: ForeignKeysType|None=None,
    foreign_keys: ForeignKeysType|None=None,
    column_order: List[str]|None=None, keep_table: str|None=None,
    **kwargs) -> Table:
    return self._orig_transform(**_merge_columns(locals(), 'types'))

@patch
def transform_sql(
    self:Table, *,
    types: dict|None=None, rename: dict|None=None, drop: Iterable|None=None, pk: Any|None=DEFAULT,
    not_null: Iterable[str]|None=None, defaults: Dict[str, Any]|None=None,
    drop_foreign_keys: Iterable[str]|None=None, add_foreign_keys: ForeignKeysType|None=None,
    foreign_keys: ForeignKeysType|None=None,
    column_order: List[str]|None=None, keep_table: str|None=None,
    **kwargs) -> List[str]:
    return self._orig_transform_sql(**_merge_columns(locals(), 'types'))

def _process_row(row, extra=None):
    data = asdict(row) if row is not None else {}
    if extra: data = data | extra
    return {k:(v.value if isinstance(v, Enum) else v) for k,v in data.items() if v is not UNSET}

@patch
def update(self:Table, updates: dict|None=None, pk_values: list|tuple|str|int|float|None=None,
           alter: bool=False, conversions: dict|None=None, xtra:dict|None=None, **kwargs) -> Any:
    scope = xtra or getattr(self, 'xtra_id', {})
    updates = _process_row(updates, kwargs | scope)
    if not updates: return {}
    if pk_values is None: pk_values = [updates[o] for o in self.pks]
    self._orig_update(pk_values, updates=updates, alter=alter, conversions=conversions, update_scope=scope)
    return self.get_last(legacy=False)


@patch
def insert_all(
    self:Table,
    records: Dict[str, Any]=None, pk=DEFAULT, foreign_keys=DEFAULT,
    column_order: Union[List[str], Default, None]=DEFAULT,
    not_null: Union[Iterable[str], Default, None]=DEFAULT,
    defaults: Union[Dict[str, Any], Default, None]=DEFAULT,
    batch_size=DEFAULT,
    hash_id: Union[str, Default, None]=DEFAULT,
    hash_id_columns: Union[Iterable[str], Default, None]=DEFAULT,
    alter: opt_bool=DEFAULT, ignore: opt_bool=DEFAULT, replace: opt_bool=DEFAULT, truncate=False,
    extracts: Union[Dict[str, str], List[str], Default, None]=DEFAULT,
    conversions: Union[Dict[str, str], Default, None]=DEFAULT,
    columns: Union[Dict[str, Any], Default, None]=DEFAULT,
    strict: opt_bool=DEFAULT,
    upsert:bool=False, analyze:bool=False, xtra:dict|None=None)->Table:
    return _insert_all(**locals())

def _insert_all(self, records, xtra, **options):
    scope = xtra or getattr(self, 'xtra_id', {})
    rows = [row | scope for r in records if (row := _process_row(r))]
    if not rows: return self._orig_insert_all(())
    return self._orig_insert_all(rows, upsert_scope=scope.keys() if options['upsert'] else (), **options)

def _write(self, record, kwargs, pk, upsert=False, **options):
    row = _process_row(record) | kwargs
    if not row: return {}
    if upsert and pk is DEFAULT: pk = self.pks
    self.insert_all([row], pk=pk, upsert=upsert, **options)
    return self.get_last(legacy=False)

@patch
def insert(
    self:Table,
    record: Dict[str, Any]=None, pk=DEFAULT, foreign_keys=DEFAULT,
    column_order: Union[List[str], Default, None]=DEFAULT,
    not_null: Union[Iterable[str], Default, None]=DEFAULT,
    defaults: Union[Dict[str, Any], Default, None]=DEFAULT,
    hash_id: Union[str, Default, None]=DEFAULT,
    hash_id_columns: Union[Iterable[str], Default, None]=DEFAULT,
    alter: opt_bool=DEFAULT,
    ignore: opt_bool=DEFAULT,
    replace: opt_bool=DEFAULT,
    extracts: Union[Dict[str, str], List[str], Default, None]=DEFAULT,
    conversions: Union[Dict[str, str], Default, None]=DEFAULT,
    columns: Union[Dict[str, Any], Default, None]=DEFAULT,
    strict: opt_bool=DEFAULT,
    **kwargs) -> Any:
    return _write(**locals())


@patch
def upsert(
    self:Table,
    record:Any=None, pk=DEFAULT, foreign_keys=DEFAULT,
    column_order: Union[List[str], Default, None]=DEFAULT,
    not_null: Union[Iterable[str], Default, None]=DEFAULT,
    defaults: Union[Dict[str, Any], Default, None]=DEFAULT,
    hash_id: Union[str, Default]|None=DEFAULT,
    hash_id_columns: Union[Iterable[str], Default, None]=DEFAULT,
    alter: Union[bool, Default]|None=DEFAULT,
    extracts: Union[Dict[str, str], List[str], Default, None]=DEFAULT,
    conversions: Union[Dict[str, str], Default, None]=DEFAULT,
    columns: Union[Dict[str, Any], Default, None]=DEFAULT,
    strict: Union[bool, Default]|None=DEFAULT,
    **kwargs) -> Any:
    return _write(upsert=True, **locals())


@patch
def lookup(
    self:Table,
    lookup_values: Dict[str, Any],
    extra_values: Dict[str, Any]|None=None,
    pk: str|None = "id",
    foreign_keys: ForeignKeysType|None=None,
    column_order: List[str]|None=None,
    not_null: Iterable[str]|None=None,
    defaults: Dict[str, Any]|None=None,
    extracts: Union[Dict[str, str], List[str], None]=None,
    conversions: Dict[str, str]|None=None,
    columns: Dict[str, Any]|None=None,
    strict: bool|None = False,
    **kwargs):
    return self._orig_lookup(**_merge_columns(locals(), 'lookup_values'))
