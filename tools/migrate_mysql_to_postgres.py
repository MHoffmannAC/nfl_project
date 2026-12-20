# ruff: noqa: T201, C901, PLR0911, PLR0912, INP001, TC002
"""Copy the app's Aiven MySQL database (`nfl`) into Postgres, schema `nfl`.

MySQL is only read. Run from the repo root:

    .venv/bin/python tools/migrate_mysql_to_postgres.py            # postgres_url from secrets
    .venv/bin/python tools/migrate_mysql_to_postgres.py --replace  # drop and redo schema nfl

Column names keep their case ("homeScore"), so SQL must quote mixed-case names.
Type choices:
- tinyint/tinyint(1) -> smallint (the app writes 0/1, which Postgres refuses for boolean)
- float/double -> double precision, datetime/timestamp -> timestamp (no time zone)
- time -> interval (pymysql returns timedelta for TIME; psycopg2 does the same for interval)
- text types -> text, AUTO_INCREMENT -> identity (counter set to MAX(id) at the end)
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path
from typing import Any

import sqlalchemy as sa
import tomllib
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.engine import Engine
from sqlalchemy.schema import AddConstraint, CreateSchema, DropSchema

MYSQL_URL = (
    "mysql+pymysql://avnadmin:{pwd}@mysql-nfl-mhoffmann-nfl.b.aivencloud.com:10448/nfl"
)
SCHEMA = "nfl"
BATCH_ROWS = 5000
BATCH_BYTES = 16_000_000


def pg_url_from(raw: str) -> str:
    """Accept Aiven's Service URI (postgres://...) and pick the psycopg2 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg2://" + raw.removeprefix(prefix)
    return raw


def pg_type(col: sa.Column) -> sa.types.TypeEngine:
    t = col.type
    unsigned = getattr(t, "unsigned", False)
    if isinstance(t, (mysql.TINYINT, sa.Boolean)):
        return sa.SmallInteger()
    if isinstance(t, mysql.SMALLINT):
        return sa.Integer() if unsigned else sa.SmallInteger()
    if isinstance(t, mysql.BIGINT):
        return sa.Numeric(20, 0) if unsigned else sa.BigInteger()
    if isinstance(t, (mysql.MEDIUMINT, sa.Integer)):
        return sa.BigInteger() if unsigned else sa.Integer()
    if isinstance(t, (mysql.FLOAT, mysql.DOUBLE, mysql.REAL, sa.Float)):
        return postgresql.DOUBLE_PRECISION()
    if isinstance(t, sa.Numeric):
        return sa.Numeric(t.precision, t.scale)
    if isinstance(t, mysql.YEAR):
        return sa.SmallInteger()
    if isinstance(t, sa.Time):
        return postgresql.INTERVAL()
    if isinstance(t, sa.DateTime):  # DATETIME and TIMESTAMP
        return postgresql.TIMESTAMP()
    if isinstance(t, sa.Date):
        return sa.Date()
    if isinstance(t, (mysql.ENUM, mysql.SET)):
        return sa.Text()
    if isinstance(t, (sa.VARCHAR, sa.CHAR)) and t.length and not isinstance(t, sa.Text):
        return sa.VARCHAR(t.length)
    if isinstance(t, sa.String):  # TEXT, MEDIUMTEXT, LONGTEXT, ...
        return sa.Text()
    if isinstance(t, (sa.LargeBinary, mysql.BINARY, mysql.VARBINARY)):
        return sa.LargeBinary()
    msg = f"No Postgres type for {col.table.name}.{col.name}: {t!r}"
    raise SystemExit(msg)


def pg_default(col: sa.Column) -> sa.DefaultClause | None:
    if col.server_default is None:
        return None
    arg = str(getattr(col.server_default, "arg", col.server_default))
    if arg.upper() in {"NULL", "'NULL'"}:
        return None
    if arg.upper().startswith(("CURRENT_TIMESTAMP", "NOW(")):
        return sa.DefaultClause(sa.text("CURRENT_TIMESTAMP"))
    return sa.DefaultClause(sa.text(arg))


def build_target(
    src_md: sa.MetaData,
) -> tuple[sa.MetaData, list[tuple[str, list[str], list[str], str]]]:
    """Tables without foreign keys, plus the foreign keys to add after the copy."""
    md = sa.MetaData(schema=SCHEMA)
    fks: list[tuple[str, list[str], list[str], str]] = []
    for src in src_md.sorted_tables:
        cols = []
        for c in src.columns:
            auto = c.autoincrement is True
            args: list[Any] = [sa.Identity(always=False)] if auto else []
            cols.append(
                sa.Column(
                    c.name,
                    pg_type(c),
                    *args,
                    primary_key=c.primary_key,
                    nullable=c.nullable,
                    autoincrement=auto,
                    server_default=None if auto else pg_default(c),
                ),
            )
        table = sa.Table(src.name, md, *cols)

        seen: set[tuple[str, ...]] = set()
        uniques = [u for u in src.constraints if isinstance(u, sa.UniqueConstraint)]
        for u in uniques:
            key = tuple(c.name for c in u.columns)
            seen.add(key)
            table.append_constraint(sa.UniqueConstraint(*key, name=u.name))
        for idx in src.indexes:
            key = tuple(c.name for c in idx.columns)
            if idx.unique and key in seen:
                continue
            # MySQL index names are per table, Postgres ones per schema.
            sa.Index(
                f"{src.name}_{idx.name}"[:63],
                *(table.c[k] for k in key),
                unique=idx.unique,
            )

        for fk in src.foreign_key_constraints:
            local = [c.name for c in fk.columns]
            remote = [
                f"{SCHEMA}.{e.column.table.name}.{e.column.name}" for e in fk.elements
            ]
            fks.append((src.name, local, remote, fk.name))

    return md, fks


def clean(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, str) and "\x00" in value:
        return value.replace("\x00", "")  # Postgres text can't hold NUL
    return value


def copy_table(
    src_engine: Engine,
    dst_engine: Engine,
    src: sa.Table,
    dst: sa.Table,
) -> int:
    names = [c.name for c in src.columns]
    insert = dst.insert()
    total = 0
    order = list(src.primary_key.columns) or list(src.columns)[:1]
    with (
        src_engine.connect().execution_options(stream_results=True) as sconn,
        dst_engine.begin() as dconn,
    ):
        result = sconn.execute(sa.select(src).order_by(*order))
        batch: list[dict[str, Any]] = []
        size = 0
        for row in result:
            rec = {n: clean(v) for n, v in zip(names, row, strict=True)}
            batch.append(rec)
            size += sum(len(v) for v in rec.values() if isinstance(v, (str, bytes)))
            if len(batch) >= BATCH_ROWS or size >= BATCH_BYTES:
                dconn.execute(insert, batch)
                total += len(batch)
                batch, size = [], 0
                print(f"\r  {src.name}: {total:,} rows", end="", flush=True)
        if batch:
            dconn.execute(insert, batch)
            total += len(batch)
    print(f"\r  {src.name}: {total:,} rows")
    return total


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--secrets", default=".streamlit/secrets.toml", type=Path)
    ap.add_argument(
        "--pg-url",
        help="target Postgres URL (default: postgres_url in secrets)",
    )
    ap.add_argument(
        "--replace",
        action="store_true",
        help=f"drop schema {SCHEMA} in Postgres first",
    )
    ap.add_argument("--tables", nargs="*", help="only these tables (for testing)")
    args = ap.parse_args()

    secrets = tomllib.loads(args.secrets.read_text())
    src_engine = sa.create_engine(MYSQL_URL.format(pwd=secrets["aiven_pwd"]))
    dst_engine = sa.create_engine(pg_url_from(args.pg_url or secrets["postgres_url"]))

    src_md = sa.MetaData()
    src_md.reflect(src_engine, only=args.tables or None)
    dst_md, fks = build_target(src_md)

    with dst_engine.begin() as conn:
        exists = conn.execute(
            sa.text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"),
            {"s": SCHEMA},
        ).first()
        if exists and not args.replace:
            sys.exit(
                f"Schema {SCHEMA} already exists in Postgres. Rerun with --replace to drop and redo it.",
            )
        if exists:
            conn.execute(DropSchema(SCHEMA, cascade=True))
        conn.execute(CreateSchema(SCHEMA))
        dst_md.create_all(
            conn,
        )  # foreign keys come after the copy: load order and orphans don't matter yet

    start = time.monotonic()
    print(f"Copying {len(src_md.tables)} tables ...")
    counts = {}
    for src in src_md.sorted_tables:
        counts[src.name] = copy_table(
            src_engine,
            dst_engine,
            src,
            dst_md.tables[f"{SCHEMA}.{src.name}"],
        )

    problems = []
    with src_engine.connect() as sconn, dst_engine.connect() as dconn:
        for name, copied in counts.items():
            n_src = sconn.execute(sa.text(f"SELECT COUNT(*) FROM `{name}`")).scalar()  # noqa: S608
            n_dst = dconn.execute(
                sa.text(f'SELECT COUNT(*) FROM {SCHEMA}."{name}"'),  # noqa: S608
            ).scalar()
            if not n_src == n_dst == copied:
                problems.append(
                    f"{name}: MySQL {n_src:,}, copied {copied:,}, Postgres {n_dst:,}",
                )

    with dst_engine.begin() as conn:
        for table in dst_md.sorted_tables:
            for col in table.columns:
                if col.identity is not None:
                    conn.execute(
                        sa.text(
                            f'SELECT setval(pg_get_serial_sequence(:t, :c), COALESCE(MAX("{col.name}"), 1), '  # noqa: S608
                            f'MAX("{col.name}") IS NOT NULL) FROM {SCHEMA}."{table.name}"',
                        ),
                        {"t": f'{SCHEMA}."{table.name}"', "c": col.name},
                    )
    for tname, local, remote, name in fks:
        fk = sa.ForeignKeyConstraint(local, remote, name=name)
        dst_md.tables[f"{SCHEMA}.{tname}"].append_constraint(fk)
        try:
            with dst_engine.begin() as conn:
                conn.execute(AddConstraint(fk))
        except sa.exc.DBAPIError as exc:
            problems.append(
                f"foreign key {name} not added: {str(exc.orig).splitlines()[0]}",
            )
    with dst_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(sa.text("ANALYZE"))

    print(f"Done in {dt.timedelta(seconds=round(time.monotonic() - start))}.")
    if problems:
        print("Problems:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    print("All row counts match and all foreign keys were added.")


if __name__ == "__main__":
    main()
