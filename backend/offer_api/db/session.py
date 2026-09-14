from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from offer_api.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    options = {"pool_pre_ping": True}
    if settings.database_url.startswith("oracle"):
        options["max_identifier_length"] = settings.oracle_max_identifier_length
    return create_engine(settings.database_url, **options)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    with get_session_factory()() as session:
        yield session
