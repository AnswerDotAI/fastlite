from dataclasses import MISSING
from typing import Any,Union,Tuple,List,Iterable
from fastcore.utils import *
from contextlib import closing
from fastcore.xtras import atomic_save, mkdir_private, private_mode
from fastcore.meta import delegates, split_kwargs
from apswutils.db import Database,Table,DEFAULT,Default,Queryable,NotFoundError
from apsw import SQLError, Connection
from enum import Enum

__all__ = ['MissingPrimaryKey', 'opt_bool', 'database', 'SQLError', 'Connection', 'Database', 'Table', 'DEFAULT', 'Default', 'Queryable', 'NotFoundError', 'MISSING']

class MissingPrimaryKey(Exception): pass

opt_bool = Union[bool, Default, None]

def _open_conn(path, private, flags):
    if str(path) != ':memory:':
        p = Path(path).expanduser()
        if private:
            mkdir_private(p.parent)
            os.close(os.open(p, os.O_CREAT | os.O_RDWR, private_mode(p.parent)))
        else: p.parent.mkdir(parents=True, exist_ok=True)
        path = str(p)
    return Connection(path, flags=flags) if flags else Connection(path)

def database(
    path,                    # File path, `':memory:'`, or existing `apsw.Connection`
    wal:bool=True,           # Enable WAL journal mode (and `synchronous=normal`)?
    flags=None,              # Optional `apsw` open flags
    *,
    private:bool=False,      # Create parent dir and DB file with `fastcore.xtras.private_mode`?
    busy_timeout:int=5000,   # Milliseconds to wait on a locked database (`0` disables)
    foreign_keys:bool=False, # Enforce `PRAGMA foreign_keys=on`?
)->Any:
    conn = path if isinstance(path, Connection) else _open_conn(path, private, flags)
    if busy_timeout: conn.set_busy_timeout(busy_timeout)
    db = Database(conn)
    if wal and str(path) != ':memory:':
        db.enable_wal()
        db.execute('pragma synchronous=normal')
    if foreign_keys: db.execute('pragma foreign_keys=on')
    return db

@patch
def backup(
    self:Database,
    path:str|Path,      # Destination SQLite file path
    private:bool=False, # Create backup file with `fastcore.xtras.private_mode`?
)->Path:
    "Write a consistent standalone SQLite backup atomically via `apsw` online backup"
    path = Path(path).expanduser()
    with atomic_save(path, private=private) as f, closing(Connection(f.name)) as dest:
        with dest.backup('main', self.conn, 'main') as b: b.step()
    return path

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

@patch
@delegates(Table.create, keep=True)
def create(self:Table, columns:Dict[str, Any]=None, *args, **kwargs):
    return _with_fields(self._orig_create, columns or {}, args, kwargs)

@patch
@delegates(Table.transform, keep=True)
def transform_sql(self:Table, *, types:dict|None=None, **kwargs) -> List[str]:
    "Build the transform SQL, accepting column types as keywords."
    options, fields = split_kwargs(self.transform, kwargs)
    return self._orig_transform_sql(types={**(types or {}), **fields}, **options)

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

def _with_fields(write, record, args, kwargs):
    options, fields = split_kwargs(write, kwargs)
    if fields: record = (asdict(record) if record is not None else {}) | fields
    return write(record, *args, **options)

@patch
@delegates(Table.insert, keep=True)
def insert(self:Table, record=None, pk=DEFAULT, *args, **kwargs) -> Any:
    "Insert a record with optional column keywords and return the inserted row."
    _with_fields(self._orig_insert, record, (pk, *args), kwargs)
    return self.get_last(legacy=False)

@patch
@delegates(Table.upsert, keep=True)
def upsert(self:Table, record=None, pk=DEFAULT, *args, **kwargs) -> Any:
    "Insert or update a record by primary key and return the row."
    if pk is DEFAULT: pk = self.pks
    _with_fields(self._orig_upsert, record, (pk, *args), kwargs)
    return self.get_last(legacy=False)

@patch
@delegates(Table.lookup, keep=True)
def lookup(self:Table, lookup_values:Dict[str, Any], *args, **kwargs):
    "Find or insert a row by its lookup values and return the key."
    return _with_fields(self._orig_lookup, lookup_values, args, kwargs)
