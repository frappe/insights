import math
import os
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path

import frappe
import frappe.utils
import ibis
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from duckdb import (
    CatalogException,
    ConnectionException,
    DependencyException,
    IOException,
    OutOfMemoryException,
)
from frappe.query_builder.functions import Max, Min
from frappe.utils import add_days, cint, get_datetime, get_files_path, now, now_datetime
from frappe.utils.background_jobs import is_job_enqueued
from ibis import _
from ibis.backends.duckdb import Backend as DuckDBBackend
from ibis.backends.sql.datatypes import DuckDBType
from ibis.common.exceptions import TableNotFound
from ibis.expr.types import Expr, Table

import insights
from insights.compat import ServiceUnavailableError
from insights.exceptions import QueryRefused, TableNotStored
from insights.insights.doctype.insights_data_source_v3.connectors.duckdb import (
    IMPORT_WRITE_LOCK_TIMEOUT,
    MEMORY_LIMIT_CONFIG_KEY,
    WRITE_LOCK_TIMEOUT,
    get_threads,
    local_duckdb_write_connection,
    local_duckdb_write_lock,
    open_local_duckdb,
    refused_by_writer,
)
from insights.insights.doctype.insights_data_source_v3.connectors.mariadb import read_pyarrow_batches
from insights.insights.doctype.insights_data_source_v3.web_tier import web_tier_settings
from insights.insights.doctype.insights_table_v3.insights_table_v3 import store_columns
from insights.resources import ResourcePool, cpu_budget, server_busy
from insights.utils import InsightsDataSourcev3, InsightsTablev3

WAREHOUSE_DB_NAME = "insights"

# A stored table unused for this long is un-stored; a table imported this
# recently is never pruned, even if nothing has queried it yet.
UNUSED_TABLE_DAYS = 30
# Cleanup holds the warehouse write lock for much longer than an import commit.
CLEANUP_LOCK_TIMEOUT = 15 * 60
# Rebuilding the file is only worth the disk and time above these thresholds.
COMPACT_MIN_FILE_SIZE = 100 * 1024 * 1024
COMPACT_MIN_FREE_RATIO = 0.2
STALE_SPILL_FOLDER_SECONDS = 24 * 60 * 60
# ibis's `create_table(overwrite=True)` fills a table of this name before
# renaming it over the target. An import that died in between, before imports
# committed in one transaction, left it behind.
LEFTOVER_TABLE_PREFIX = "ibis_duckdb_table_"
DEFAULT_ROW_LIMIT = 10_00_000
IMPORT_TIMEOUT = 30 * 60
# A batch is read and written this many chunks at a time, so an import holds a
# chunk in memory, not a batch. A chunk is a row group of the batch's parquet
# file, and DuckDB commits many small row groups with more memory than a few
# large ones, so a chunk is no smaller than MIN_CHUNK_MEMORY (MB).
CHUNKS_PER_BATCH = 10
MIN_CHUNK_MEMORY = 8
# ibis backends whose `to_pyarrow_batches` streams rows with the types `to_pyarrow`
# gives, since their `to_pyarrow` reads it whole. SQLite's reads the whole result
# anyway, and DuckDB's and BigQuery's convert types apart from `to_pyarrow`.
STREAMING_BACKENDS = ("postgres", "mssql", "clickhouse")
# DuckDB's memory runs past its limit, by about 85 MB and a buffer per thread
# and column: committing 46 columns at a 1 GB limit took 1.1 GB with two threads
# and 1.6 GB with eight, and 304 columns fit 341 MB only with one thread. So a
# commit gets one thread and a share of the import's limit, no less than
# COMMIT_MIN_MEMORY (MB). One that still runs out runs once more with the whole
# limit, and a site that sets its own DuckDB limit keeps it.
COMMIT_THREADS = 1
COMMIT_MEMORY_SHARE = 2 / 3
COMMIT_MIN_MEMORY = 128


def row_limit(table_row_limit: int | None = None) -> int:
    return (
        table_row_limit
        or frappe.db.get_single_value("Insights Settings", "max_records_to_sync")
        or DEFAULT_ROW_LIMIT
    )


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# A request that reads the data store holds a slot from the moment it opens the
# store until it ends, so the Python that builds the query and shapes its rows
# is inside the bound, not only DuckDB. A full pool is waited on briefly, then
# answered with a 503 the frontend retries; a waiting request holds a web
# thread, so few may wait.
SLOTS_CONFIG_KEY = "insights_data_store_slots"
MAX_SLOTS = 16
SLOT_WAIT = 3
SLOT_RETRY_AFTER = 2
# a data store query must end before the web tier kills its request
WEB_TIMEOUT_SHARE = 0.75

# A writer, such as an import that commits, holds the store alone, so a read waits
# for it. A waiting request holds a web thread and its client retries a busy
# answer, so it waits briefly. A background job has no client to retry for it.
READ_LOCK_WAIT = 2
JOB_READ_LOCK_WAIT = 60
READ_LOCK_RETRY_INTERVAL = 0.25


def read_lock_waiters() -> ResourcePool:
    """The requests that may wait for a writer at once: a quarter of the web
    threads, as for a slot, so the rest of the site still answers."""
    web_tier = web_tier_settings()
    places = max(1, web_tier.workers * web_tier.threads // 4) if web_tier else data_store_slots()
    return ResourcePool(
        "insights:data_store_read_lock",
        places,
        # once another site's reads hold a place, one site keeps to half of them
        per_site=math.ceil(places / 2),
        lease_seconds=READ_LOCK_WAIT + SLOT_WAIT + 5,
    )


class ProcessSlot:
    """The data store slots one process may hold. DuckDB's memory limit and
    threads are per process and sized for the slots it may hold; the pool alone
    would let one gthread worker take every slot, and its queries would share
    one query's memory.

    A hold ends with its pool lease, so a request whose release never ran does
    not lock its process out for good."""

    def __init__(self):
        self._lock = threading.Lock()
        self._holders = {}

    def acquire(self, capacity: int, hold: float) -> object | None:
        with self._lock:
            now = time.monotonic()
            self._holders = {h: until for h, until in self._holders.items() if until > now}
            if len(self._holders) >= capacity:
                return None
            holder = object()
            self._holders[holder] = now + hold
            return holder

    def release(self, holder: object):
        with self._lock:
            self._holders.pop(holder, None)


_process_slot = ProcessSlot()


def data_store_slots() -> int:
    """How many data store queries this server runs at once: the cores left after
    a quarter is kept for everything else, at `get_threads` per query."""
    if slots := cint(frappe.conf.get(SLOTS_CONFIG_KEY)):
        return slots
    cores = max(1, int(cpu_budget()))
    reserve = max(1, cores // 4)
    return max(2, min((cores - reserve) // get_threads(), MAX_SLOTS))


def slots_per_process() -> int:
    """The slots one process may hold: an even split among gunicorn's workers.
    Outside gunicorn one process serves every request, so it may hold them all."""
    slots = data_store_slots()
    if not (web_tier := web_tier_settings()):
        return slots
    return math.ceil(slots / web_tier.workers)


def data_store_pool() -> ResourcePool:
    slots = data_store_slots()
    web_tier = web_tier_settings()
    timeout = web_tier.timeout if web_tier else None
    return ResourcePool(
        "insights:data_store",
        slots,
        # one user, API client or site cannot take every slot
        per_site=math.ceil(slots / 2),
        per_user=math.ceil(slots / 2),
        max_waiters=max(1, web_tier.workers * web_tier.threads // 4) if web_tier else slots,
        # a request lives no longer than the web tier lets it
        lease_seconds=timeout + 5 if timeout else get_data_store_time_limit() + 60,
    )


def take_data_store_slot():
    # background jobs and the CLI do not hold a web thread, and have no one to
    # answer busy to
    if getattr(frappe.local, "request", None) is None:
        return
    if getattr(frappe.local, "insights_data_store_slot", None):
        return
    pool = data_store_pool()
    # not waited on: a waiting thread is not in the pool's waiting line, which
    # bounds how many web threads wait. The client retries the busy answer
    if not (process_slot := _process_slot.acquire(slots_per_process(), hold=pool.lease_seconds)):
        raise server_busy(SLOT_RETRY_AFTER)
    lease = pool.acquire(wait=SLOT_WAIT)
    if not lease:
        _process_slot.release(process_slot)
        raise server_busy(SLOT_RETRY_AFTER)
    started = getattr(frappe.local, "insights_data_store_started", None) or time.monotonic()
    frappe.local.insights_data_store_slot = (pool, lease, started, process_slot)


def release_data_store_slot():
    frappe.local.insights_data_store_started = None
    if slot := getattr(frappe.local, "insights_data_store_slot", None):
        frappe.local.insights_data_store_slot = None
        pool, lease, _started, process_slot = slot
        try:
            pool.release(lease)
        finally:
            _process_slot.release(process_slot)


def yield_data_store_slot():
    """Give the slot back while the request waits on another request's run. A
    slot it takes again keeps the request's start, so its time limit does not
    start over."""
    if slot := getattr(frappe.local, "insights_data_store_slot", None):
        release_data_store_slot()
        frappe.local.insights_data_store_started = slot[2]


def get_data_store_time_limit() -> int:
    """Seconds a data store query may run: Max Execution Time, as for a live
    query, but never so long that the web tier kills the worker first. A request
    that runs several queries shares the web tier's time among them."""
    from insights.insights.doctype.insights_settings.insights_settings import get_max_execution_time

    limit = get_max_execution_time()
    if (web_tier := web_tier_settings()) and web_tier.timeout:
        left = web_tier.timeout * WEB_TIMEOUT_SHARE
        if slot := getattr(frappe.local, "insights_data_store_slot", None):
            left -= time.monotonic() - slot[2]
        limit = min(limit, int(left))
    return max(1, limit)


class Warehouse:
    def __init__(self):
        pass

    def get_db_path(self) -> str:
        folder_path = os.path.realpath(get_files_path(is_private=1))
        folder_path = os.path.join(folder_path, "insights_data_warehouse")
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
        return os.path.join(os.path.realpath(folder_path), f"{WAREHOUSE_DB_NAME}.duckdb")

    def get_connection(self, database: str | None = None, read_only: bool = True) -> DuckDBBackend:
        path = self.get_db_path()

        db = open_local_duckdb(
            path,
            read_only=read_only,
            allowed_dir=str(Path(tempfile.gettempdir())) if not read_only else None,
        )

        if database:
            db.raw_sql(f"USE '{database}'")

        return db

    def get_read_connection(self, database: str | None = None) -> DuckDBBackend:
        """Take a slot and open the store to read, waiting out a writer that holds it.

        A request gives its slot back while it waits. When the wait is over it is
        answered busy, and a background job gets DuckDB's own error.
        """
        in_request = getattr(frappe.local, "request", None) is not None
        deadline = time.monotonic() + (READ_LOCK_WAIT if in_request else JOB_READ_LOCK_WAIT)
        waiters = place = None

        try:
            while True:
                take_data_store_slot()
                try:
                    return self.get_connection(database, read_only=True)
                except (IOException, ConnectionException) as e:
                    if not refused_by_writer(e):
                        raise
                    yield_data_store_slot()
                    if in_request and not place:
                        waiters = read_lock_waiters()
                        place = waiters.acquire()
                    if time.monotonic() >= deadline or (in_request and not place):
                        if in_request:
                            raise server_busy(SLOT_RETRY_AFTER) from e
                        raise
                time.sleep(READ_LOCK_RETRY_INTERVAL)
        finally:
            if place:
                waiters.release(place)

    def create_database(self, database: str):
        with self.get_write_connection() as db:
            with suppress(CatalogException):
                db.create_database(database)

    @property
    def db(self) -> DuckDBBackend:
        if WAREHOUSE_DB_NAME not in insights.db_connections:
            insights.db_connections[WAREHOUSE_DB_NAME] = self.get_read_connection()

        return insights.db_connections[WAREHOUSE_DB_NAME]

    @contextmanager
    def get_write_connection(
        self, database: str | None = None, timeout: int = WRITE_LOCK_TIMEOUT
    ) -> Generator[DuckDBBackend, None, None]:
        path = self.get_db_path()
        allowed_dir = str(Path(tempfile.gettempdir()))

        with local_duckdb_write_connection(
            path, cache_key=WAREHOUSE_DB_NAME, allowed_dir=allowed_dir, timeout=timeout
        ) as db:
            if database:
                db.raw_sql(f"USE '{database}'")
            yield db

    def get_table(self, data_source: str, table_name: str) -> "WarehouseTable":
        return WarehouseTable(data_source, table_name)

    def get_table_writer(
        self,
        table_name: str,
        schema: ibis.Schema,
        database: str = "main",
        mode: str = "replace",
        primary_key_column: str = "",
        cursor_column: str = "",
        bookmark: str | None = None,
        memory_limit: int | None = None,
        log_fn=None,
    ) -> "WarehouseTableWriter":
        """Create a table writer for batch inserts with automatic cleanup.

        Usage:
            with warehouse.get_table_writer("table", schema, database="my_schema") as writer:
                writer.insert(df1)
                writer.insert(df2)
            # On successful exit, data is committed to warehouse
            # On exception, temp files are cleaned up automatically
        """
        return WarehouseTableWriter(
            table_name,
            table_schema=schema,
            database=database,
            mode=mode,
            primary_key_column=primary_key_column,
            cursor_column=cursor_column,
            bookmark=bookmark,
            memory_limit=memory_limit,
            log_fn=log_fn,
        )


class WarehouseTableWriter:
    """Handles batch inserts to warehouse tables using temporary parquet files.

    This class abstracts the complexity of batch imports by:
    - Writing each batch to a temporary parquet file
    - On commit, reading all parquet files and inserting into DuckDB
    - On rollback/failure, cleaning up all temporary files

    The writer only acquires a write connection during the final commit phase,
    minimizing lock contention for long-running imports.
    """

    def __init__(
        self,
        table_name: str,
        table_schema: ibis.Schema,
        database: str = "main",
        mode: str = "replace",
        primary_key_column: str = "",
        cursor_column: str = "",
        bookmark: str | None = None,
        memory_limit: int | None = None,
        log_fn=None,
    ):
        self.database = database
        self.table_name = table_name
        self.table_schema = table_schema
        self.mode = mode
        self.primary_key_column = primary_key_column
        self.cursor_column = cursor_column
        self.bookmark = bookmark
        self.memory_limit = memory_limit  # MB, for the commit
        self._log = log_fn or (lambda *args, **kwargs: None)

        self._temp_dir: Path | None = None
        self._parquet_files: list[Path] = []
        self._committed = False
        self._batch_count = 0

    def __enter__(self) -> "WarehouseTableWriter":
        self._temp_dir = Path(tempfile.mkdtemp(prefix="insights_import_"))
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.rollback()
            return False

        if not self._committed:
            self.commit()

        self._cleanup_temp_dir()
        return False

    def insert(self, data: pd.DataFrame | pa.Table | Expr) -> Expr:
        if self._temp_dir is None:
            raise RuntimeError("WarehouseTableWriter must be used as a context manager")

        # switch to memory backend for writing to temp directory
        data = ibis.memtable(data)

        parquet_path = self._temp_dir / f"batch_{self._batch_count + 1}.parquet"
        self._log(f"Writing batch {self._batch_count + 1}")
        data.to_parquet(parquet_path)

        self._parquet_files.append(parquet_path)
        self._batch_count += 1

        return ibis.read_parquet(parquet_path)

    def insert_batches(self, batches: pa.RecordBatchReader) -> int:
        """Write record batches to one parquet file as they are read, so one is in memory at a time."""
        if self._temp_dir is None:
            raise RuntimeError("WarehouseTableWriter must be used as a context manager")

        parquet_path = self._temp_dir / f"batch_{self._batch_count + 1}.parquet"
        self._log(f"Writing batch {self._batch_count + 1}")
        rows = 0
        with pq.ParquetWriter(parquet_path, batches.schema) as file:
            for batch in batches:
                file.write_batch(batch)
                rows += batch.num_rows

        self._parquet_files.append(parquet_path)
        self._batch_count += 1
        return rows

    def commit(self) -> int:
        if self._committed:
            return 0

        if not self._parquet_files:
            self._committed = True
            self._cleanup_temp_dir()
            return 0

        # Arrow keeps the memory the batches freed for its next ones, which DuckDB cannot use
        pa.default_memory_pool().release_unused()

        try:
            total_rows = self._commit_within_limit()
            self._committed = True
        finally:
            self._cleanup_temp_dir()

        return total_rows

    def _commit_within_limit(self) -> int:
        memory = self.commit_memory()
        if memory is None:
            return self._commit(None)
        limit = max(self.memory_limit, COMMIT_MIN_MEMORY)
        for attempt in sorted({memory, limit}):
            try:
                return self._commit(attempt)
            except OutOfMemoryException as error:
                if attempt == limit:
                    raise OutOfMemoryException(
                        f"Committing '{self.table_name}' needs more than {limit} MB. "
                        "Raise Max Memory Usage in Insights Settings and import it again."
                    ) from error
                self._log(f"The commit needs more than {attempt} MB, committing again with {limit} MB")

    def commit_memory(self) -> int | None:
        """MB DuckDB may use to commit, or None to keep its own limit."""
        if not self.memory_limit or frappe.conf.get(MEMORY_LIMIT_CONFIG_KEY):
            return None
        return max(int(self.memory_limit * COMMIT_MEMORY_SHARE), COMMIT_MIN_MEMORY)

    def _commit(self, memory: int | None) -> int:
        with insights.warehouse.get_write_connection(timeout=IMPORT_WRITE_LOCK_TIMEOUT) as db:
            self._log(f"Committing {len(self._parquet_files)} parquet files to '{self.table_name}'")

            if memory:
                db.raw_sql(f"SET memory_limit = '{memory}MB'")
                db.raw_sql(f"SET threads = {COMMIT_THREADS}")

            with suppress(CatalogException):
                db.create_database(self.database)

            db.raw_sql(f"USE '{self.database}'")

            self._log(f"Switched to '{self.database}' database")

            parquet_glob = str(self._temp_dir / "*.parquet")
            merged = db.read_parquet(parquet_glob)
            rows = int(merged.count().execute())

            with transaction(db):
                if self._table_exists(db) and self.mode in ("append", "upsert"):
                    self._add_missing_columns(db, merged)
                    self._delete_from_bookmark(db)
                    if self.mode == "append":
                        db.insert(self.table_name, merged)
                    elif self.mode == "upsert":
                        self._upsert(db, merged)
                else:
                    db.create_table(self.table_name, merged, schema=self.table_schema, overwrite=True)

            self._log("Commit completed.")
            return rows

    def _table_exists(self, db: DuckDBBackend) -> bool:
        return self.table_name in db.list_tables()

    def _add_missing_columns(self, db: DuckDBBackend, incoming: Table) -> None:
        """Add columns the source has gained since the last import.

        ibis inserts by name only while the source columns are a subset of the
        target's; a new source column otherwise falls back to positional order.
        """
        existing_schema = db.table(self.table_name).schema()

        for name, dtype in incoming.schema().items():
            if name in existing_schema:
                continue
            column_type = DuckDBType.to_string(dtype)
            self._log(f"New column '{name}' ({column_type}), adding it to '{self.table_name}'")
            table = quote_ident(self.table_name)
            db.raw_sql(f"ALTER TABLE {table} ADD COLUMN {quote_ident(name)} {column_type}")

    def _delete_from_bookmark(self, db: DuckDBBackend) -> None:
        """Drop the stored rows the run read again and no key matches, so they are copied once.

        An upsert matches the others by key and keeps the columns it does not read.
        """
        if self.bookmark is None:
            return
        condition = f"{quote_ident(self.cursor_column)} >= ?"
        if self.mode == "upsert":
            condition += f" AND {quote_ident(self.primary_key_column)} IS NULL"
        self._log(f"Deleting stored rows where {condition}, with {self.bookmark}")
        db.raw_sql(
            f"DELETE FROM {quote_ident(self.table_name)} WHERE {condition}", parameters=[self.bookmark]
        )

    def _upsert(self, db: DuckDBBackend, incoming: Table) -> None:
        if not self.primary_key_column or not self.cursor_column:
            raise RuntimeError("Upsert mode requires both cursor and primary key columns")

        source_query = ibis.to_sql(incoming, dialect="duckdb", pretty=False)
        merge_stmt = self._build_merge_statement(source_query, incoming.schema().names)
        self._log(f"MERGE Query:\n{merge_stmt}")
        db.raw_sql(merge_stmt)

    def _build_merge_statement(self, source_query: str, columns: Sequence[str]) -> str:
        source_alias = "source"
        target_alias = "target"

        def qualified_column(name: str, table: str) -> str:
            return f"{table}.{quote_ident(name)}"

        assignments = ", ".join(
            f"{quote_ident(name)} = {qualified_column(name, source_alias)}" for name in columns
        )
        insert_columns = ", ".join(quote_ident(name) for name in columns)
        insert_values = ", ".join(qualified_column(name, source_alias) for name in columns)

        return (
            f"MERGE INTO {quote_ident(self.table_name)} AS {target_alias} "
            f"USING ({source_query}) AS {source_alias} "
            f"ON {qualified_column(self.primary_key_column, target_alias)} = "
            f"{qualified_column(self.primary_key_column, source_alias)} "
            f"WHEN MATCHED THEN UPDATE SET {assignments} "
            f"WHEN NOT MATCHED THEN INSERT ({insert_columns}) VALUES ({insert_values})"
        )

    def rollback(self) -> None:
        """Rollback and cleanup all temporary files."""
        self._log("Rolling back and cleaning up temporary files")
        self._cleanup_temp_dir()

    def _cleanup_temp_dir(self) -> None:
        """Remove the temporary directory and all parquet files."""
        if self._temp_dir and self._temp_dir.exists():
            with suppress(OSError):
                shutil.rmtree(self._temp_dir)
        self._temp_dir = None
        self._parquet_files = []
        self._log("Temporary files cleaned up.")

    @property
    def batch_count(self) -> int:
        """Number of batches inserted so far."""
        return self._batch_count


@contextmanager
def transaction(db: DuckDBBackend):
    db.con.begin()
    try:
        yield
    except BaseException:
        db.con.rollback()
        raise
    db.con.commit()


class WarehouseTable:
    def __init__(self, data_source: str, table_name: str):
        from insights.insights.doctype.insights_table_v3.insights_table_v3 import get_table_name

        self.data_source = data_source
        self.table_name = table_name
        self.schema = get_warehouse_schema_name(data_source)
        self.warehouse_table_name = frappe.scrub(table_name)
        self.table_doc_name = get_table_name(data_source, table_name)

        self.validate()

    def validate(self):
        if not self.data_source:
            frappe.throw("Data Source is required.")
        if not self.table_name:
            frappe.throw("Table Name is required.")

    def get_ibis_table(self, import_if_not_exists: bool = True) -> Expr:
        try:
            return insights.warehouse.db.table(self.warehouse_table_name, database=self.schema)
        except TableNotFound:
            if import_if_not_exists:
                self.check_source_active()
                self.announce_missing_table(import_running=self.enqueue_import())
                remote_table = self.get_remote_table()
                return insights.warehouse.db.create_table(
                    self.warehouse_table_name,
                    schema=remote_table.schema(),
                    database=self.schema,
                    temp=True,
                    overwrite=True,
                )
            else:
                frappe.throw(
                    frappe._("{0} of {1} is not stored in the Data Store").format(
                        self.table_name, self.data_source
                    ),
                    TableNotStored,
                )
        except ServiceUnavailableError:
            # every data store slot is taken, or a writer holds the store: the client retries a 503
            raise
        except Exception as e:
            frappe.log_error(e)
            frappe.throw("Error accessing the data warehouse. Please try again.")

    def check_source_active(self):
        """Refuse a reader before an import is queued for a source whose connection failed.

        Only the reader is refused. The status is set when the source is saved, so a
        scheduled or an admin's import still tries, and fails with a log if it must.
        """
        if frappe.db.get_value("Insights Data Source v3", self.data_source, "status") == "Inactive":
            frappe.throw(
                frappe._(
                    "{0} is inactive: its connection failed when it was last saved. "
                    "Fix it and save it again to read {1}."
                ).format(self.data_source, self.table_name),
                QueryRefused,
            )

    def announce_missing_table(self, import_running: bool = False):
        """Say that the empty table the reader is about to get is not the real one.

        A miss substitutes an empty table of the right shape so the chart still
        renders while the import runs. That is indistinguishable from a table
        which genuinely holds no rows, so a table whose import keeps failing
        reads as a legitimate zero.

        enqueue_import already speaks for a job that is queued or running, and
        the newest log stays "Failed" until that job starts — so announcing the
        old failure as well would contradict it. Only the gap it leaves is ours.
        """
        frappe.logger().warning(
            f"{self.table_name} of {self.data_source} is not in the data warehouse, "
            "serving an empty table in its place"
        )

        if import_running or not self.last_import_failed():
            return

        insights.create_toast(
            f"The last import of {self.table_name} failed, so it has no rows yet. "
            "A fresh import is queued. Check the table's import logs in the data store.",
            title="Import Failed",
            type="error",
            duration=7,
        )

    def last_import_failed(self) -> bool:
        log = frappe.qb.DocType("Insights Table Import Log")
        last_status = (
            frappe.qb.from_(log)
            .select(log.status)
            .where((log.data_source == self.data_source) & (log.table_name == self.table_name))
            .orderby(log.creation, order=frappe.qb.desc)
            .limit(1)
            .run()
        )
        return bool(last_status) and last_status[0][0] == "Failed"

    def get_remote_table(self) -> Expr:
        ds = InsightsDataSourcev3.get_doc(self.data_source)
        remote_table = ds.get_ibis_table(self.table_name)
        # the only read of the source schema in the warehouse path, so it is the
        # one place that can record the columns without paying for them twice
        store_columns(self.data_source, self.table_name, remote_table.schema())
        return remote_table

    def enqueue_import(self) -> bool:
        """Queue an import for this table. True when one was already under way."""
        if frappe.db.get_value("Insights Data Source v3", self.data_source, "type") == "REST API":
            frappe.throw("Import not supported for API data sources")

        # the import would fail in the job, after a toast that it started
        if not frappe.db.exists("Insights Table v3", self.table_doc_name):
            frappe.throw(
                frappe._("{0} is not in the table list of {1}. Update its tables if it is new.").format(
                    self.table_name, self.data_source
                ),
                QueryRefused,
            )

        importer = WarehouseTableImporter(self)
        return importer.enqueue_import()

    def drop(self) -> None:
        """Drop this table from the warehouse. No-op if it does not exist."""
        with insights.warehouse.get_write_connection() as db:
            db.drop_table(self.warehouse_table_name, database=self.schema, force=True)


class CursorBatch:
    """A batch read in cursor order, passed on a chunk at a time.

    A full batch can end partway through the rows at its last cursor value, so it
    holds those rows back for the next batch to read whole. A batch that is not
    full ends the table, and passes them on too.
    """

    def __init__(self, reader: pa.RecordBatchReader, cursor_column: str, batch_size: int):
        self.reader = reader
        self.cursor_column = cursor_column
        self.batch_size = batch_size
        self.num_rows = 0
        self.held = reader.schema.empty_table()

    @property
    def full(self) -> bool:
        return self.num_rows >= self.batch_size

    @property
    def last(self):
        """The cursor value of the rows held back."""
        return self.held[self.cursor_column][0].as_py()

    def rows(self) -> pa.RecordBatchReader:
        return pa.RecordBatchReader.from_batches(self.reader.schema, self._pass_on())

    def _pass_on(self) -> Generator[pa.RecordBatch, None, None]:
        for chunk in self.reader:
            if not chunk.num_rows:
                continue
            self.num_rows += chunk.num_rows
            rows = pa.concat_tables([self.held, pa.Table.from_batches([chunk])])
            start = start_of_last_value(rows[self.cursor_column])
            # one row group per chunk, not one more for the rows held back from the last
            yield from rows.slice(0, start).combine_chunks().to_batches()
            self.held = rows.slice(start)

        if not self.full:
            yield from self.held.combine_chunks().to_batches()


def start_of_last_value(values: pa.ChunkedArray) -> int:
    """Where the run of rows sharing the last value begins, in rows sorted on that value."""
    last = values[-1]
    differs = pc.fill_null(pc.not_equal(values, last), True) if last.is_valid else pc.is_valid(values)
    positions = pc.indices_nonzero(differs)
    return positions[-1].as_py() + 1 if len(positions) else 0


class WarehouseTableImporter:
    def __init__(self, table: WarehouseTable):
        self.table = table
        self.remote_table: Table = None
        self.remote_table_schema = None
        self.cursor_column = ""
        self.dedupe_key_column = ""
        self.warehouse_table_name = ""
        self.sync_strategy = "Append Only"
        self.writer_mode = "replace"  # overridden to "append" for incremental syncs
        self.bookmark = None

        self.resumed = False

        self.log = None
        self.last_log_time = None
        self.settings = frappe._dict()

    def import_in_progress(self):
        log = frappe.qb.DocType("Insights Table Import Log")
        return frappe.db.exists(
            log,
            (
                (log.data_source == self.table.data_source)
                & (log.table_name == self.table.table_name)
                & (log.status == "In Progress")
                & log.ended_at.isnull()
            ),
        )

    def enqueue_import(self) -> bool:
        """Queue an import for this table. True when one was already under way."""
        job_id = import_job_id(self.table.data_source, self.table.table_name)

        if is_job_enqueued(job_id) or self.import_in_progress():
            insights.create_toast(
                f"Import for {self.table.table_name} is in progress."
                "You may not see the results till the import is completed.",
                title="Import In Progress",
                type="info",
                duration=7,
            )
            return True

        enqueue_warehouse_table_import(
            data_source=self.table.data_source,
            table_name=self.table.table_name,
        )
        return False

    def start_import(self):
        from insights.insights.doctype.insights_data_source_v3.insights_data_source_v3 import (
            db_connections,
        )

        with db_connections():
            self.prepare_log()
            try:
                self.prepare_settings()
                self.prepare_remote_table()
                self.start_batch_import()
            except Exception:
                if self.log.status != "Failed":
                    self.log.status = "Failed"
                    self._log(frappe.get_traceback())
                raise
            finally:
                self.update_log()
                self.capture_outcome()

        insights.create_toast(
            f"Imported {self.table.table_name} to the data store. "
            "Please refresh the query to see the updated data.",
            title="Import Completed",
            type="success",
            duration=7,
        )

    def prepare_log(self):
        self.log = frappe.new_doc("Insights Table Import Log")
        self.log.db_insert()
        self.log.db_set(
            {
                "data_source": self.table.data_source,
                "table_name": self.table.table_name,
                "started_at": frappe.utils.now(),
                "status": "In Progress",
            },
            commit=True,
        )

        insights.create_toast(
            f"Importing {self.table.table_name} to the data store. "
            "You may not see the results till the import is completed.",
            title="Import Started",
            duration=7,
        )

    def prepare_settings(self) -> dict:
        table_doc = frappe.get_value(
            "Insights Table v3",
            self.table.table_doc_name,
            [
                "row_limit",
                "before_import_script",
                "sync_mode",
                "sync_strategy",
                "sync_cursor_column",
                "sync_primary_key_column",
                "sync_from",
                "last_sync_bookmark",
            ],
            as_dict=True,
        )
        if not table_doc:
            # the table list was refreshed, or the source deleted, after this import was queued
            frappe.throw(
                frappe._("{0} is not in the table list of {1}.").format(
                    self.table.table_name, self.table.data_source
                ),
                frappe.DoesNotExistError,
            )
        self.settings.row_limit = row_limit(table_doc.row_limit)
        self.settings.before_import_script = table_doc.before_import_script or ""
        self.settings.memory_limit = (
            frappe.db.get_single_value("Insights Settings", "max_memory_usage") or 512
        )
        self.settings.sync_mode = table_doc.sync_mode or "Full"
        self.settings.sync_strategy = table_doc.sync_strategy or "Append Only"
        self.settings.sync_cursor_column = table_doc.sync_cursor_column or ""
        self.settings.sync_primary_key_column = table_doc.sync_primary_key_column or ""
        self.settings.sync_from = table_doc.sync_from  # Datetime or None
        self.settings.last_sync_bookmark = table_doc.last_sync_bookmark or ""
        self.log.db_set(
            {
                "row_limit": self.settings.row_limit,
                "memory_limit": self.settings.memory_limit,
            },
            commit=True,
        )
        self._log(
            f"Settings: sync_mode={self.settings.sync_mode}"
            f", strategy={self.settings.sync_strategy}"
            f", cursor={self.settings.sync_cursor_column or 'N/A'}"
            f", key={self.settings.sync_primary_key_column or 'N/A'}"
            f", sync_from={self.settings.sync_from or 'N/A'}"
            f", bookmark={self.settings.last_sync_bookmark or 'N/A'}"
            f", row_limit={self.settings.row_limit}"
        )

    def _disable_statement_timeout(self):
        """Disable statement timeout on the remote connection.

        Import jobs are long-running background tasks managed by the queue
        worker, so the user-facing max_execution_time limit should not apply.
        """
        backend = insights.db_connections.get(self.table.data_source)
        if backend is None:
            return
        with suppress(Exception):  # nosemgrep - only MariaDB knows the variable, and only MariaDB set a limit
            backend.raw_sql("SET MAX_STATEMENT_TIME=0")
        if backend.name == "mysql":
            # a batch streams while its chunks are written, and the server waits on each
            backend.raw_sql(f"SET SESSION net_write_timeout = {IMPORT_TIMEOUT}")

    def prepare_remote_table(self) -> Expr:
        self.remote_table = self.table.get_remote_table()
        self._disable_statement_timeout()

        if self.settings.sync_mode == "Incremental":
            self._prepare_incremental_table()
        else:
            self._prepare_full_table()

        self.remote_table_schema = self.remote_table.schema()
        self.log.db_set("query", ibis.to_sql(self.remote_table), commit=True)

    def _apply_before_import_script(self) -> None:
        if self.settings.before_import_script:
            from .ibis_utils import exec_with_return

            self.remote_table = exec_with_return(
                self.settings.before_import_script, {"table": self.remote_table}
            )

    def _prepare_full_table(self) -> None:
        if hasattr(self.remote_table, "creation"):
            self.cursor_column = "creation"
        elif hasattr(self.remote_table, "timestamp"):
            self.cursor_column = "timestamp"
        else:
            self.cursor_column = ""

        self.dedupe_key_column = ""

        self._apply_before_import_script()
        self.remote_table = self.apply_limit(self.remote_table)
        self.writer_mode = "replace"

    def _prepare_incremental_table(self) -> None:
        self.cursor_column = self.settings.sync_cursor_column
        self.dedupe_key_column = self.settings.sync_primary_key_column
        self.sync_strategy = self.settings.sync_strategy or "Append Only"

        self._apply_before_import_script()

        # Rows at the bookmark may still arrive after a run, so each run reads them again
        self.bookmark = self._resolve_incremental_bookmark()
        self._log(f"Incremental sync: {self.cursor_column} >= {self.bookmark}")
        self.remote_table = self.remote_table.filter(_[self.cursor_column] >= self.bookmark)

        self.writer_mode = "upsert" if self.sync_strategy == "Update or Insert" else "append"

    def _resolve_incremental_bookmark(self):
        """Return the newest cursor value in the store, or Sync From for a table not stored yet.

        `last_sync_bookmark` is saved after the store's commit, in another database.
        A run that commits and then fails to save it would read its rows again and
        append them twice.

        A read-only open gives up sooner than another import's commit may take, so
        the read waits on the write connection as the commit does.
        """
        with insights.warehouse.get_write_connection(timeout=IMPORT_WRITE_LOCK_TIMEOUT) as db:
            try:
                stored = db.table(self.table.warehouse_table_name, database=self.table.schema)
                bookmark = stored[self.cursor_column].max().execute()
            except TableNotFound:
                bookmark = None

        if pd.notna(bookmark):
            self.resumed = True
            return str(bookmark)

        if self.settings.sync_from:
            return str(self.settings.sync_from)

        frappe.throw(
            f"Incremental sync for <b>{self.table.table_name}</b> has no bookmark and no Sync From date. "
            "Set a <b>Sync From</b> date on the table to define where the first import should start."
        )

    def apply_limit(self, table: Expr) -> Expr:
        if not self.cursor_column:
            return table.limit(self.settings.row_limit)

        pk = self.cursor_column
        cutoff_row = (
            table.order_by(ibis.desc(pk, nulls_first=False))
            # OFFSET to the Nth row
            # Only selects the pk column so the query is a covering index scan
            .limit(1, offset=self.settings.row_limit - 1)
            .select(pk)
            .execute()
        )

        if len(cutoff_row) == 0:
            return table

        cutoff_value = cutoff_row[pk].iloc[0]
        self._log(f"Row limit cutoff: {pk} >= {cutoff_value}")

        # replace LIMIT with WHERE clause
        return table.filter(_[pk] >= cutoff_value)

    def start_batch_import(self):
        self.warehouse_table_name = self.table.warehouse_table_name

        try:
            batch_size = self.calculate_batch_size()
            with insights.warehouse.get_table_writer(
                self.warehouse_table_name,
                self.remote_table_schema,
                database=self.table.schema,
                mode=self.writer_mode,
                primary_key_column=self.dedupe_key_column,
                cursor_column=self.cursor_column,
                bookmark=self.bookmark,
                memory_limit=self.settings.memory_limit,
                log_fn=self._log,
            ) as writer:
                total_rows = self.process_batches(batch_size, writer)
                self.log.rows_imported = total_rows
            self.update_insights_table()
            self.log.status = "Completed"
            self._log("Import completed successfully.")
        except Exception as e:
            self.log.status = "Failed"
            self._log(f"Error:\n{frappe.get_traceback()}")
            raise e

    def calculate_batch_size(self) -> int:
        sample_size = 10
        sample_rows = self.remote_table.head(sample_size).execute()
        total_size = sum(sample_rows[column].memory_usage(deep=True) for column in sample_rows.columns)
        row_size = total_size / sample_size / (1024 * 1024)
        batch_size = int(self.settings.memory_limit / row_size)
        self.log.db_set(
            {
                "row_size": row_size * 1024,
                "batch_size": batch_size,
            },
            commit=True,
        )
        return batch_size

    def calculate_chunk_size(self, batch_size: int) -> int:
        memory_limit = self.settings.memory_limit
        chunk_memory = max(memory_limit / CHUNKS_PER_BATCH, MIN_CHUNK_MEMORY)
        return max(min(int(batch_size * chunk_memory / memory_limit), batch_size), 1)

    def process_batches(self, batch_size: int, writer: WarehouseTableWriter) -> int:
        """Read the source in batches that never split the rows sharing a cursor value.

        A full batch keeps the rows before its last cursor value, and the next batch
        starts at that value. One query per batch: a second one would scan a source
        whose cursor has no index twice.

        A table without a cursor has no order to page on, so one query reads it
        whole, a chunk at a time.
        """
        chunk_size = self.calculate_chunk_size(batch_size)
        if not self.cursor_column:
            total_rows = self.write_batch(writer, self.read_batch(writer, self.remote_table, chunk_size))
            self._log(f"Total Batches: {writer.batch_count} Total Rows: {total_rows}")
            return total_rows

        cursor = _[self.cursor_column]
        ordered = ibis.asc(self.cursor_column, nulls_first=True)
        remaining = self.remote_table
        total_rows = 0

        while True:
            query = remaining.order_by(ordered).head(batch_size)
            batch = CursorBatch(self.read_batch(writer, query, chunk_size), self.cursor_column, batch_size)
            written = self.write_batch(writer, batch.rows())
            total_rows += written
            if not batch.full:
                break

            last = batch.last
            # free the rows it held back before the next batch reads them again
            del batch
            if written:
                remaining = self.remote_table.filter(cursor >= last)
            else:
                # one cursor value, or NULL, holds more rows than a batch
                at_last, after_last = self.get_group_filters(last)
                total_rows += self.write_batch(
                    writer, self.read_batch(writer, self.remote_table.filter(at_last), chunk_size)
                )
                remaining = self.remote_table.filter(after_last)

        self._log(f"Total Batches: {writer.batch_count} Total Rows: {total_rows}")
        return total_rows

    def get_group_filters(self, value) -> tuple[Expr, Expr]:
        """Filters for the rows at a cursor value and the rows after it."""
        cursor = _[self.cursor_column]
        if value is None:
            return cursor.isnull(), cursor.notnull()
        return cursor == value, cursor > value

    def read_batch(self, writer: WarehouseTableWriter, query: Expr, chunk_size: int) -> pa.RecordBatchReader:
        self._log(f"Processing batch: {writer.batch_count + 1}")
        self._log(f"Batch Query: \n{ibis.to_sql(query)}")
        db = ibis.get_backend(query)
        if db.name == "mysql":
            return read_pyarrow_batches(db, query, chunk_size)
        if db.name in STREAMING_BACKENDS:
            return query.to_pyarrow_batches(chunk_size=chunk_size)
        # the others read the whole batch at once
        return query.to_pyarrow().to_reader(max_chunksize=chunk_size)

    def write_batch(self, writer: WarehouseTableWriter, rows: pa.RecordBatchReader) -> int:
        count = writer.insert_batches(rows)
        self._log(f"Rows: {count}")
        return count

    def capture_outcome(self):
        """Report how the import ended, and nothing about what it read.

        The table, the source and the query stay here. Only the outcome, the
        size and the duration travel, and the counts as buckets.
        """
        from insights.telemetry import capture, duration_bucket, rows_bucket

        rows = self.log.rows_imported or 0
        capture(
            "data_store_imported",
            outcome="ok" if self.log.status == "Completed" else "failed",
            hit_row_limit=self.hit_row_limit(rows),
            rows_bucket=rows_bucket(rows),
            duration_bucket=duration_bucket(self.log.time_taken or 0),
            resumed=self.resumed,
        )

    def hit_row_limit(self, rows: int) -> bool:
        """An incremental run is never capped, so only a full one can reach the limit."""
        if self.settings.sync_mode != "Full" or not self.settings.row_limit:
            return False
        return rows >= self.settings.row_limit

    def update_log(self):
        ended_at = frappe.utils.now()
        self.log.db_set(
            {
                "ended_at": ended_at,
                "time_taken": frappe.utils.time_diff_in_seconds(ended_at, self.log.started_at),
            },
            commit=True,
        )

    def update_insights_table(self):
        t = InsightsTablev3.get_doc(
            {
                "data_source": self.table.data_source,
                "table": self.table.table_name,
            }
        )
        t.stored = 1
        t.last_synced_on = frappe.utils.now()

        if self.settings.sync_mode == "Incremental" and self.cursor_column:
            new_bookmark = self._read_warehouse_bookmark()
            if new_bookmark is not None:
                t.last_sync_bookmark = str(new_bookmark)
            self._log(f"Bookmark updated: {self.cursor_column} = {new_bookmark}")

        t.save(ignore_permissions=True)

    def _read_warehouse_bookmark(self):
        """Query DuckDB for the MAX cursor value after a successful incremental import.

        Reading from the warehouse (not the remote query) ensures the bookmark
        matches what was actually committed, surviving partial failures.
        """
        try:
            wh_table = insights.warehouse.db.table(
                self.table.warehouse_table_name, database=self.table.schema
            )
            return wh_table[self.cursor_column].max().execute()
        except Exception:
            self._log("Warning: could not read bookmark from warehouse table.")
            return None

    def _log(self, message: str, commit: bool = True):
        if self.last_log_time is None:
            self.last_log_time = time.monotonic()
            elapsed = 0.0
        else:
            current_time = time.monotonic()
            elapsed = current_time - self.last_log_time
            self.last_log_time = current_time

        self.log.log_output(f"[{now()}] [{elapsed:.1f}s] {message}", commit=commit)


def import_job_id(data_source: str, table_name: str) -> str:
    return f"import_{frappe.scrub(data_source)}_{frappe.scrub(table_name)}"


def enqueue_warehouse_table_import(data_source: str, table_name: str):
    job_id = import_job_id(data_source, table_name)
    frappe.enqueue(
        "insights.insights.doctype.insights_data_source_v3.data_warehouse.execute_warehouse_table_import",
        data_source=data_source,
        table_name=table_name,
        queue="long",
        timeout=IMPORT_TIMEOUT,
        job_id=job_id,
        deduplicate=True,
    )


def execute_warehouse_table_import(data_source: str, table_name: str):
    table = WarehouseTable(data_source, table_name)
    importer = WarehouseTableImporter(table)
    try:
        importer.start_import()
    finally:
        # with two places, each import would otherwise wait for a free one up to
        # a 4-minute scheduler tick: 60 nightly imports would wait about an hour
        start_next_imports()


def start_next_imports():
    """Start the next due tables as the scheduler would, whoever's import just ended.

    A reader whose query found a table missing queues its import, and the
    imports this one starts must not run as that reader.
    """
    from insights.api.data_store import sync_tables

    user = frappe.session.user
    frappe.set_user("Administrator")  # nosemgrep - frappe.enqueue takes the session's user
    try:
        sync_tables()
    except Exception:
        frappe.log_error(title="Error starting the next due table imports")
    finally:
        frappe.set_user(user)  # nosemgrep - gives the job back its own user


def get_warehouse_schema_name(data_source: str) -> str:
    """Return the DuckDB schema name for a given data source name."""
    return frappe.scrub(data_source).replace(".", "_")


def cleanup_data_store():
    """Weekly: un-store unused tables, drop orphans from DuckDB, compact the file.

    Pruning is reversible by design — `get_ibis_table(import_if_not_exists=True)`
    re-imports a dropped table the next time a query needs it.
    """
    logger = frappe.logger()

    pruned = prune_unused_tables()
    # DuckDB work is not part of this transaction: commit the docs first so a
    # later failure leaves an orphan for next week, not a `stored` table whose
    # warehouse table has already been dropped.
    frappe.db.commit()  # nosemgrep

    dropped, kept = drop_orphan_warehouse_tables()
    compacted = compact_warehouse()
    spill_folders = drop_stale_spill_folders()

    summary = {
        "tables_pruned": len(pruned),
        "orphans_dropped": len(dropped),
        "orphans_kept": len(kept),
        "size_before": compacted[0] if compacted else None,
        "size_after": compacted[1] if compacted else None,
        "spill_folders_dropped": spill_folders,
    }
    logger.info(f"Data store cleanup: {summary}")
    return summary


def drop_stale_spill_folders() -> int:
    """Drop the spill folders of processes that stopped without closing DuckDB,
    such as a worker the OOM killer took. A folder a query spills into is
    written to, so one untouched for a day is not in use, unless its process on
    this host still runs: DuckDB keeps an open store's folder and does not make
    it again."""
    parent = Path(f"{insights.warehouse.get_db_path()}.tmp")
    if not parent.is_dir():
        return 0
    cutoff = time.time() - STALE_SPILL_FOLDER_SECONDS
    dropped = 0
    for folder in parent.iterdir():
        with suppress(OSError):
            if folder.is_dir() and folder.stat().st_mtime < cutoff and not _runs_here(folder.name):
                shutil.rmtree(folder, ignore_errors=True)
                dropped += 1
    return dropped


def _runs_here(spill_folder: str) -> bool:
    host, _, pid = spill_folder.rpartition("-")
    if host != socket.gethostname() or not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False  # nosemgrep - no such process is the answer: it stopped
    except PermissionError:
        return True  # nosemgrep - the process exists, under another user
    return True


def prune_unused_tables() -> list[str]:
    """Flip `stored` off for tables no query has read in `UNUSED_TABLE_DAYS`.

    Incremental tables are never pruned: re-importing them restarts from
    `sync_from` and history the source has purged since is unrecoverable.
    """
    logger = frappe.logger()
    cutoff = add_days(now_datetime(), -UNUSED_TABLE_DAYS)

    retention = frappe.db.get_value(
        "Logs To Clear",
        {"parent": "Log Settings", "ref_doctype": "Insights Query Execution Log"},
        "days",
    )
    if retention is not None and retention < UNUSED_TABLE_DAYS:
        logger.info(
            "Data store cleanup: execution log retention is shorter than the unused window, skipping prune"
        )
        return []

    candidates = frappe.get_all(
        "Insights Table v3",
        filters={"stored": 1},
        fields=["name", "data_source", "table", "sync_mode"],
    )
    candidates = [t for t in candidates if t.sync_mode != "Incremental"]
    if not candidates:
        return []

    last_used = get_last_execution_per_table()
    first_imported = get_first_import_per_table()

    pruned = []
    for table in candidates:
        key = (table.data_source, table.table)

        used_on = last_used.get(key)
        if used_on and used_on > cutoff:
            continue

        imported_on = first_imported.get(key)
        if imported_on and imported_on > cutoff:
            # Stored recently but not queried yet — give it time to be used.
            continue

        frappe.db.set_value(
            "Insights Table v3",
            table.name,
            {"stored": 0, "last_synced_on": None, "last_sync_bookmark": None},
            update_modified=False,
        )
        pruned.append(table.name)

        reason = f"last execution {(now_datetime() - used_on).days}d ago" if used_on else "never executed"
        logger.info(f"Data store cleanup: pruned '{table.name}' ({reason})")

    return pruned


def get_last_execution_per_table() -> dict[tuple[str, str], object]:
    """Map (data_source, table) to when a query last read it.

    A query execution counts as usage of every table its dependency chain
    reads, not just the tables it names directly — nested queries are not
    logged separately.
    """
    ExecutionLog = frappe.qb.DocType("Insights Query Execution Log")
    executions = (
        frappe.qb.from_(ExecutionLog)
        .select(ExecutionLog.query, Max(ExecutionLog.creation).as_("last_executed_on"))
        .groupby(ExecutionLog.query)
        .run(as_dict=True)
    )
    executions = {r.query: get_datetime(r.last_executed_on) for r in executions if r.query}
    if not executions:
        return {}

    references = frappe.get_all(
        "Insights Query Reference",
        fields=["query", "ref_type", "data_source", "table_name", "ref_query"],
    )
    query_deps: dict[str, list[str]] = {}
    table_deps: dict[str, list[tuple[str, str]]] = {}
    for ref in references:
        if ref.ref_type == "Query" and ref.ref_query:
            query_deps.setdefault(ref.query, []).append(ref.ref_query)
        elif ref.ref_type == "Table" and ref.table_name:
            table_deps.setdefault(ref.query, []).append((ref.data_source, ref.table_name))

    last_used: dict[tuple[str, str], object] = {}
    for query, executed_on in executions.items():
        visited = set()
        stack = [query]
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            for key in table_deps.get(node, []):
                if key not in last_used or last_used[key] < executed_on:
                    last_used[key] = executed_on
            stack.extend(query_deps.get(node, []))

    return last_used


def get_first_import_per_table() -> dict[tuple[str, str], object]:
    ImportLog = frappe.qb.DocType("Insights Table Import Log")
    imports = (
        frappe.qb.from_(ImportLog)
        .select(
            ImportLog.data_source,
            ImportLog.table_name,
            Min(ImportLog.creation).as_("first_imported_on"),
        )
        .where(ImportLog.status == "Completed")
        .groupby(ImportLog.data_source, ImportLog.table_name)
        .run(as_dict=True)
    )
    return {(r.data_source, r.table_name): get_datetime(r.first_imported_on) for r in imports}


def drop_orphan_warehouse_tables() -> tuple[list[str], list[str]]:
    """Drop warehouse tables that no longer have a `stored` doc behind them.

    A table is dropped only if the drop is reversible: a doc says a source sync
    can re-import it, a live table replaced it, a live table holds what a
    Leftover Table held, or it holds no rows. The sweep keeps and reports
    anything else, because its rows may be the only copy.

    Returns (dropped, kept).
    """
    logger = frappe.logger()

    expected = get_stored_warehouse_tables() | get_import_job_warehouse_tables()
    replaceable = expected | get_reimportable_warehouse_tables()
    flat_prefixes = get_legacy_flat_prefixes()

    dropped, kept, occupied = [], [], set()
    with insights.warehouse.get_write_connection(timeout=CLEANUP_LOCK_TIMEOUT) as db:
        tables = db.raw_sql(
            "select schema_name, table_name from duckdb_tables() where database_name = current_database()"
        ).fetchall()

        for schema, table in tables:
            if (schema, table) in expected:
                occupied.add(schema)
                continue

            successor = resolve_legacy_flat_table(schema, table, flat_prefixes)
            if (schema, table) not in replaceable and successor not in replaceable:
                # A count that fails reads as "not empty". The sweep deletes
                # nothing it could not look inside first.
                rows = count_table_rows(db, schema, table)
                if rows and is_superseded_leftover(db, schema, table, rows, expected):
                    rows = 0
                if rows != 0:
                    kept.append(f"{schema}.{table}")
                    occupied.add(schema)
                    report_unexplained_orphan(schema, table, rows)
                    continue

            db.raw_sql(f"DROP TABLE IF EXISTS {quote_identifier(schema)}.{quote_identifier(table)}")
            dropped.append(f"{schema}.{table}")
            logger.info(f"Data store cleanup: dropped '{schema}.{table}' (orphan: no matching doc)")

        schemas = db.raw_sql(
            "select schema_name from duckdb_schemas() "
            "where database_name = current_database() and not internal"
        ).fetchall()
        for (schema,) in schemas:
            if schema == "main" or schema in occupied:
                continue
            # Anything else still in the schema (a view, a sequence) keeps it.
            with suppress(DependencyException):
                db.raw_sql(f"DROP SCHEMA IF EXISTS {quote_identifier(schema)}")
                logger.info(f"Data store cleanup: dropped empty schema '{schema}'")

    return dropped, kept


def is_superseded_leftover(
    db: DuckDBBackend, schema: str, table: str, rows: int, expected: set[tuple[str, str]]
) -> bool:
    """Whether a live table holds at least what this Leftover Table holds.

    A leftover holds the rows a dead import was writing. A live table in the
    same schema with the same column names and as many rows or more is that
    import's table, re-imported since, so the leftover adds nothing.
    """
    if not table.startswith(LEFTOVER_TABLE_PREFIX):
        return False

    columns = get_column_names(db, schema, table)
    for live_schema, live_table in expected:
        if live_schema != schema or get_column_names(db, schema, live_table) != columns:
            continue
        live_rows = count_table_rows(db, schema, live_table)
        if live_rows is not None and live_rows >= rows:
            frappe.logger().info(
                f"Data store cleanup: '{schema}.{table}' is a leftover of '{schema}.{live_table}'"
            )
            return True

    return False


def get_column_names(db: DuckDBBackend, schema: str, table: str) -> set[str]:
    query = (
        "select column_name from duckdb_columns() "
        "where database_name = current_database() and schema_name = ? and table_name = ?"
    )
    return {name for (name,) in db.raw_sql(query, parameters=[schema, table]).fetchall()}


def get_stored_warehouse_tables() -> set[tuple[str, str]]:
    """Where the source sync says its live tables are."""
    return {
        (get_warehouse_schema_name(t.data_source), frappe.scrub(t.table))
        for t in frappe.get_all("Insights Table v3", filters={"stored": 1}, fields=["data_source", "table"])
    }


def get_import_job_warehouse_tables() -> set[tuple[str, str]]:
    """Where import jobs write, named the way they write it.

    `WarehouseTableWriter` sets no `stored` flag, so a job's table reads as an
    orphan. The pair comes from the data source's `schema` field and the job's
    `table_name` because those are the two values `TableWriter` hands to DuckDB.
    Disabled jobs count — their rows are still the only copy.
    """
    schemas = {
        d.name: d.get("schema")
        for d in frappe.get_all("Insights Data Source v3", fields=["name", "`schema`"])
    }
    return {
        # "main" is `WarehouseTableWriter`'s own default for an unset schema.
        (schemas.get(job.data_source) or "main", job.table_name)
        for job in frappe.get_all("Insights Table Import Job", fields=["data_source", "table_name"])
        if job.table_name
    }


def get_reimportable_warehouse_tables() -> set[tuple[str, str]]:
    """Warehouse tables a source sync can rebuild, so dropping them loses nothing.

    Read from the docs rather than from this run's prune, so a run that died
    between the prune and the sweep does not leave a table nothing ever drops.
    """
    return {
        (get_warehouse_schema_name(t.data_source), frappe.scrub(t.table))
        for t in frappe.get_all(
            "Insights Table v3",
            filters={"stored": 0},
            fields=["data_source", "table", "sync_mode"],
        )
        if t.sync_mode != "Incremental"
    }


def get_legacy_flat_prefixes() -> list[tuple[str, str]]:
    """(name prefix, warehouse schema) per data source, longest prefix first.

    A source name can itself contain dots, so a flat name has to be split
    against the known sources rather than on its first dot.
    """
    prefixes = [
        (f"{frappe.scrub(name)}.", get_warehouse_schema_name(name))
        for name in frappe.get_all("Insights Data Source v3", pluck="name")
    ]
    return sorted(prefixes, key=lambda p: len(p[0]), reverse=True)


def resolve_legacy_flat_table(schema: str, table: str, prefixes) -> tuple[str, str] | None:
    """Map a flat `main."<source>.<table>"` name to the table that replaced it.

    Tables lived in `main` under a dotted name before the move to one schema
    per data source. The rename left the old copies behind. A flat table is
    safe to drop once its successor is accounted for.
    """
    if schema != "main":
        return None

    for prefix, source_schema in prefixes:
        if table.startswith(prefix):
            return (source_schema, frappe.scrub(table[len(prefix) :]))

    return None


def count_table_rows(db: DuckDBBackend, schema: str, table: str) -> int | None:
    """Rows in a warehouse table, or None if the count itself failed."""
    try:
        query = f"select count(*) from {quote_identifier(schema)}.{quote_identifier(table)}"
        return int(db.raw_sql(query).fetchone()[0])
    except Exception:
        frappe.logger().exception(f"Data store cleanup: could not count rows in '{schema}.{table}'")
        return None


def report_unexplained_orphan(schema: str, table: str, rows: int | None) -> None:
    """Report a table the sweep refused to drop.

    An `Error Log` outlives `logs/frappe.log`, which rotated before anyone
    could ask what happened to seven months of imports.
    """
    held = f"{rows} rows" if rows is not None else "an unknown number of rows (the count failed)"
    frappe.logger().error(f"Data store cleanup: kept '{schema}.{table}' (unexplained orphan, {held})")
    frappe.log_error(
        title="Data store cleanup kept an unexplained table",
        message=(
            f"'{schema}.{table}' holds {held}. Nothing claims it with `stored = 1`, so the "
            "cleanup cannot tell whether a re-import would bring it back.\n\n"
            "The table was left in place. Either claim it from the writer that maintains it, "
            "or drop it by hand once you know what it holds."
        ),
    )


def compact_warehouse() -> tuple[int, int] | None:
    """Rebuild the warehouse file to reclaim disk, if it is worth doing.

    `DROP TABLE` reuses freed blocks but never shrinks the file, so the only
    way down from the high-water mark is copying the live data into a fresh
    file and swapping it in. Returns (size before, size after), or None when
    the rebuild was skipped or failed.
    """
    logger = frappe.logger()

    path = insights.warehouse.get_db_path()
    if not os.path.exists(path):
        return None

    size_before = os.path.getsize(path)
    if size_before < COMPACT_MIN_FILE_SIZE:
        return None

    folder = os.path.dirname(path)
    new_path = f"{path}.compact"

    with local_duckdb_write_lock(
        path, cache_key=WAREHOUSE_DB_NAME, timeout=CLEANUP_LOCK_TIMEOUT
    ) as lock_timeout:
        # ATTACH-ing the new file needs the warehouse folder allowed, not tmp.
        db = open_local_duckdb(path, read_only=False, allowed_dir=folder, lock_timeout=lock_timeout)
        try:
            if get_free_block_ratio(db) < COMPACT_MIN_FREE_RATIO:
                return None
            copy_database_to(db, new_path)
        except Exception:
            logger.exception("Data store cleanup: failed to compact the warehouse, keeping the old file")
            with suppress(OSError):
                os.remove(new_path)
            return None
        finally:
            db.disconnect()

        # Still under the lock: no one can open the old file mid-swap.
        with suppress(OSError):
            os.remove(f"{path}.wal")
        os.rename(new_path, path)

    size_after = os.path.getsize(path)
    logger.info(f"Data store cleanup: compacted warehouse {size_before} → {size_after} bytes")
    return size_before, size_after


def copy_database_to(db: DuckDBBackend, new_path: str) -> None:
    with suppress(OSError):
        os.remove(new_path)

    database = db.raw_sql("select current_database()").fetchone()[0]
    db.raw_sql(f"ATTACH '{escape_sql_string(new_path)}' AS compacted")
    try:
        db.raw_sql(f"COPY FROM DATABASE {quote_identifier(database)} TO compacted")
    finally:
        db.raw_sql("DETACH compacted")


def get_free_block_ratio(db: DuckDBBackend) -> float:
    # Free block accounting only reflects earlier drops after a checkpoint.
    db.raw_sql("CHECKPOINT")
    total_blocks, free_blocks = db.raw_sql(
        "select total_blocks, free_blocks from pragma_database_size() "
        "where database_name = current_database()"
    ).fetchone()
    return free_blocks / total_blocks if total_blocks else 0.0


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def escape_sql_string(value: str) -> str:
    return value.replace("'", "''")


def is_warehouse(backend: DuckDBBackend):
    args = getattr(backend, "_con_args", None)
    if args and isinstance(args, tuple) and len(args) > 0:
        warehouse_db_path = insights.warehouse.get_db_path()
        return args[0] == warehouse_db_path
    return False
