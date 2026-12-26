"""Local SQLite lifecycle and short, explicit transactions."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.models.shortlist import Base


class Database:
    def __init__(self, path: str | Path):
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)),
            connect_args={"check_same_thread": False},
            hide_parameters=True,
        )

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys = ON").close()

        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[Session]:
        with self.sessions.begin() as session:
            # Python's sqlite3 legacy mode does not begin a transaction for reads.
            # An explicit write lock makes revision checks and writes atomic.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            yield session

    def close(self) -> None:
        self.engine.dispose()
