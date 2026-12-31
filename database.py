from sqlmodel import SQLModel, create_engine, Session, select
from sqlalchemy import func, text
from typing import Callable, Iterable, List, Optional, Tuple
import os
import shutil
import time
from config import DATABASE_URL, DATA_DIR
from models import DownloadTask

engine = create_engine(DATABASE_URL, echo=False, connect_args={"check_same_thread": False, "timeout": 30})

_SQLITE_PATH = DATABASE_URL[len("sqlite:///"):] if DATABASE_URL.startswith("sqlite:///") else None

_LEGACY_DOWNLOADTASK_COLUMNS = {
    "total_files": "INTEGER NOT NULL DEFAULT 1",
    "completed_files": "INTEGER NOT NULL DEFAULT 0",
    "output_path": "VARCHAR",
    "download_folder": "VARCHAR",
    "total_size_mb": "FLOAT NOT NULL DEFAULT 0",
    "current_file_size_mb": "FLOAT NOT NULL DEFAULT 0",
    "current_file_name": "VARCHAR",
    "seeders": "INTEGER",
    "rd_status": "VARCHAR",
    "error_code": "INTEGER",
    "retry_count": "INTEGER NOT NULL DEFAULT 0",
    "last_retry_time": "FLOAT",
    "cleanup_error": "VARCHAR",
    "download_to_server": "BOOLEAN NOT NULL DEFAULT 1",
}


def _migration_001_legacy_columns(connection) -> None:
    """Add columns introduced after the initial schema for existing SQLite installs."""
    columns = {row[1] for row in connection.execute(text("PRAGMA table_info(downloadtask)"))}
    for name, definition in _LEGACY_DOWNLOADTASK_COLUMNS.items():
        if name not in columns:
            connection.execute(text(f"ALTER TABLE downloadtask ADD COLUMN {name} {definition}"))


def _migration_002_downloadtask_indexes(connection) -> None:
    """Index status and added_time for filtered/paginated queue and history queries."""
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_downloadtask_status ON downloadtask (status)"))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_downloadtask_added_time ON downloadtask (added_time)"))
    connection.execute(
        text("CREATE INDEX IF NOT EXISTS ix_downloadtask_status_added_time ON downloadtask (status, added_time)")
    )


MIGRATIONS: List[Tuple[int, str, Callable]] = [
    (1, "add_legacy_downloadtask_columns", _migration_001_legacy_columns),
    (2, "add_downloadtask_status_and_added_time_indexes", _migration_002_downloadtask_indexes),
]

LATEST_SCHEMA_VERSION = MIGRATIONS[-1][0]


def _ensure_schema_version_table(connection) -> None:
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            "version INTEGER PRIMARY KEY, "
            "applied_at REAL NOT NULL, "
            "description TEXT NOT NULL"
            ")"
        )
    )


def get_schema_version(target_engine=None) -> int:
    eng = target_engine or engine
    with eng.connect() as connection:
        _ensure_schema_version_table(connection)
        row = connection.execute(text("SELECT COALESCE(MAX(version), 0) FROM schema_version")).fetchone()
        return int(row[0]) if row and row[0] is not None else 0


def run_migrations(target_engine=None) -> int:
    """Apply pending numbered SQLite migrations recorded in schema_version."""
    eng = target_engine or engine
    if not str(eng.url).startswith("sqlite"):
        return 0
    with eng.connect() as connection:
        _ensure_schema_version_table(connection)
        applied = {
            int(row[0])
            for row in connection.execute(text("SELECT version FROM schema_version")).fetchall()
        }
        for version, description, fn in MIGRATIONS:
            if version in applied:
                continue
            fn(connection)
            connection.execute(
                text(
                    "INSERT INTO schema_version (version, applied_at, description) "
                    "VALUES (:version, :applied_at, :description)"
                ),
                {"version": version, "applied_at": time.time(), "description": description},
            )
        connection.commit()
    return LATEST_SCHEMA_VERSION


def create_db_and_tables(target_engine=None):
    eng = target_engine or engine
    SQLModel.metadata.create_all(eng)
    # SQLite-only tunables for homelab reliability (WAL survives crashes better
    # under concurrent readers like health checks + WebSocket loops).
    if str(eng.url).startswith("sqlite"):
        with eng.connect() as connection:
            connection.execute(text("PRAGMA journal_mode=WAL"))
            connection.execute(text("PRAGMA busy_timeout=30000"))
            connection.execute(text("PRAGMA synchronous=NORMAL"))
            connection.commit()
        run_migrations(eng)


def get_session():
    with Session(engine) as session:
        yield session


def save_task(task: DownloadTask):
    # All task fields are assigned in Python; retain them after commit without
    # issuing a SELECT to refresh each progress update.
    with Session(engine, expire_on_commit=False) as session:
        session.add(task)
        session.commit()
    return task


def delete_task_db(task_id: str):
    with Session(engine) as session:
        task = session.get(DownloadTask, task_id)
        if task:
            session.delete(task)
            session.commit()
            return True
    return False


def get_all_tasks() -> List[DownloadTask]:
    with Session(engine) as session:
        return list(session.exec(select(DownloadTask)).all())


def query_tasks(
    *,
    status: Optional[str] = None,
    statuses: Optional[Iterable[str]] = None,
    from_time: Optional[float] = None,
    to_time: Optional[float] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    target_engine=None,
) -> Tuple[List[DownloadTask], int]:
    """Return (page_items, total_count) ordered newest-first using indexed columns."""
    eng = target_engine or engine
    conditions = []
    if status is not None:
        conditions.append(DownloadTask.status == status)
    if statuses is not None:
        status_list = list(statuses)
        if not status_list:
            return [], 0
        conditions.append(DownloadTask.status.in_(status_list))
    if from_time is not None:
        conditions.append(DownloadTask.added_time >= from_time)
    if to_time is not None:
        conditions.append(DownloadTask.added_time < to_time)

    with Session(eng) as session:
        count_stmt = select(func.count()).select_from(DownloadTask)
        items_stmt = select(DownloadTask).order_by(DownloadTask.added_time.desc())
        for cond in conditions:
            count_stmt = count_stmt.where(cond)
            items_stmt = items_stmt.where(cond)
        total = int(session.exec(count_stmt).one())
        if offset > 0:
            items_stmt = items_stmt.offset(offset)
        if limit is not None:
            items_stmt = items_stmt.limit(limit)
        items = list(session.exec(items_stmt).all())
        return items, total


def get_task(task_id: str) -> Optional[DownloadTask]:
    with Session(engine) as session:
        return session.get(DownloadTask, task_id)


def backup_db(keep: int = 7) -> Optional[str]:
    """Create a timestamped SQLite backup under <data_dir>/backups. SQLite-only."""
    if not _SQLITE_PATH:
        return None
    try:
        src = _SQLITE_PATH
        if not os.path.isfile(src):
            return None
        backup_dir = os.path.join(str(DATA_DIR), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(backup_dir, f"downloads-{stamp}-{os.getpid()}.db")
        counter = 1
        while os.path.exists(dest):
            counter += 1
            dest = os.path.join(backup_dir, f"downloads-{stamp}-{os.getpid()}-{counter}.db")
        shutil.copy2(src, dest)
        existing = sorted(
            f for f in os.listdir(backup_dir) if f.startswith("downloads-") and f.endswith(".db")
        )
        for stale in existing[: max(0, len(existing) - keep)]:
            try:
                os.remove(os.path.join(backup_dir, stale))
            except OSError:
                pass
        return dest
    except OSError:
        return None
