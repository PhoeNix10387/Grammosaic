"""Explicit account-table creation, without schema upgrades or account seeding."""

from sqlalchemy import Connection

from grammosaic.platform.database import Base, Database
from grammosaic.storage.accounts import SessionRecord, UserRecord


def initialize_accounts(database: Database | Connection) -> None:
    """Create missing account tables; never alter existing tables or delete records."""
    Base.metadata.create_all(
        database.engine if isinstance(database, Database) else database,
        tables=[UserRecord.__table__, SessionRecord.__table__],
        checkfirst=True,
    )
