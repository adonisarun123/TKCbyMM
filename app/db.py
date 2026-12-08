from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_is_sqlite = settings.database_url.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
)

if _is_sqlite:
    # WAL lets the web pages read while a background run is writing.
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from . import models  # noqa: F401  (registers the tables)

    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all() makes new tables but never alters existing ones, so add new columns here."""
    columns = {c["name"] for c in inspect(engine).get_columns("domains")}
    if "gsc_account_id" not in columns:
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE domains ADD COLUMN gsc_account_id INTEGER "
                "REFERENCES google_accounts(id) ON DELETE SET NULL"
            ))
    if "schedule_set_at" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE domains ADD COLUMN schedule_set_at DATETIME"))
