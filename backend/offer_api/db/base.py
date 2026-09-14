import hashlib

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from offer_api.db.naming import get_name_map


def _short_name(constraint, table) -> str:
    columns = ",".join(column.name for column in constraint.columns)
    target = ",".join(element.target_fullname for element in getattr(constraint, "elements", ()))
    expression = str(getattr(constraint, "sqltext", ""))
    value = f"{constraint.__class__.__name__}:{table.name}:{columns}:{target}:{expression}"
    return hashlib.sha1(value.encode("ascii")).hexdigest()[:16]


ORACLE_NAMING_CONVENTION = {
    "ix": "ix_%(short_name)s",
    "uq": "uq_%(short_name)s",
    "ck": "ck_%(short_name)s",
    "fk": "fk_%(short_name)s",
    "pk": "pk_%(short_name)s",
    "short_name": _short_name,
}

POSTGRESQL_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

NAMING_CONVENTION = (
    ORACLE_NAMING_CONVENTION
    if get_name_map().source is not None
    else POSTGRESQL_NAMING_CONVENTION
)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
