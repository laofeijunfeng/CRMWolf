from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.orm import Session


class _DBAPICursor(Protocol):
    def execute(self, statement: str) -> object: ...

    def close(self) -> None: ...


class _DBAPIConnection(Protocol):
    def cursor(self) -> _DBAPICursor: ...


settings = get_settings()

engine = create_engine(
    settings.get_database_url(),
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    echo=False,
)


# MySQL 会话: 北京时区; 连接排序规则对齐表默认 utf8mb4_general_ci,
# 否则 CAST/字面量生成的字符串 (utf8mb4_0900_ai_ci) 与列混用时报 1267.
@event.listens_for(engine, "connect")
def set_session_defaults(dbapi_connection: _DBAPIConnection, _connection_record: object) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("SET time_zone = '+08:00', collation_connection = 'utf8mb4_general_ci'")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Typed declarative base shared by all ORM models."""


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
