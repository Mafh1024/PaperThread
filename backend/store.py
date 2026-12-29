import hashlib
import json
import os
import time

from sqlalchemy import (
    Column,
    Float,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    select,
)
from sqlalchemy.dialects.mysql import LONGTEXT

db = create_engine(
    os.getenv("DATABASE_URL", "sqlite:///paperthread.sqlite"), pool_pre_ping=True
)
schema = MetaData()
records = Table(
    "pt_records",
    schema,
    Column("kind", String(24), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("updated", Float(53)),
    Column("payload", Text().with_variant(LONGTEXT(), "mysql")),
    mysql_charset="utf8mb4",
)


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(kind, id, value):
    with db.begin() as con:
        data = dict(updated=time.time(), payload=json.dumps(value, ensure_ascii=False))
        if not con.execute(
            records.update()
            .where(records.c.kind == kind, records.c.id == id)
            .values(**data)
        ).rowcount:
            con.execute(records.insert().values(kind=kind, id=id, **data))


def read(kind, id, ttl=None):
    with db.connect() as con:
        row = con.execute(
            select(records).where(records.c.kind == kind, records.c.id == id)
        ).first()
        if row and (not ttl or time.time() - row.updated < ttl):
            return json.loads(row.payload)
