from __future__ import annotations

import json
from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, Enum, JSON, String
from sqlalchemy.dialects.oracle import CLOB
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator, TypeEngine


class PortableJSON(TypeDecorator[Any]):
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        if dialect.name == "oracle":
            return dialect.type_descriptor(CLOB())
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        if value is not None and dialect.name == "oracle":
            return json.dumps(value, ensure_ascii=False)
        return value

    def process_result_value(self, value: Any, dialect: Dialect) -> Any:
        if value is not None and dialect.name == "oracle":
            raw = value.read() if hasattr(value, "read") else value
            if isinstance(raw, (str, bytes)):
                return json.loads(raw)
        return value


class PortableEnum(TypeDecorator[StrEnum]):
    impl = String
    cache_ok = True

    def __init__(self, enum_class: type[StrEnum], name: str, native_enum: bool = True) -> None:
        self.enum_class = enum_class
        self.enum_name = name
        self.native_enum = native_enum
        self.length = max(len(member.value) for member in enum_class)
        super().__init__(length=self.length)

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql" and self.native_enum:
            return dialect.type_descriptor(
                Enum(
                    self.enum_class,
                    name=self.enum_name,
                    values_callable=lambda members: [member.value for member in members],
                )
            )
        return dialect.type_descriptor(String(self.length))

    def process_bind_param(self, value: StrEnum | str | None, dialect: Dialect) -> str | None:
        return value.value if isinstance(value, self.enum_class) else value

    def process_result_value(self, value: str | None, dialect: Dialect) -> StrEnum | None:
        return self.enum_class(value) if value is not None else None


class PortableBoolean(TypeDecorator[bool]):
    impl = Boolean
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "oracle":
            return dialect.type_descriptor(String(1))
        return dialect.type_descriptor(Boolean())

    def process_bind_param(self, value: bool | None, dialect: Dialect) -> bool | str | None:
        if value is None or dialect.name != "oracle":
            return value
        return "1" if value else "0"

    def process_result_value(self, value: Any, dialect: Dialect) -> bool | None:
        if value is None:
            return None
        return value in (True, 1, "1", "Y", "y") if dialect.name == "oracle" else bool(value)
