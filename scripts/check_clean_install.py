"""Read a SQLite and a PostgreSQL database with the installed package, as a new user would.

Run it where sdc-agents was installed without the dev extra, so a driver the package forgot to
require is missing here too. CHECK_POSTGRES is the address of a throwaway PostgreSQL database: the
check makes and drops a table in it.
"""

import asyncio
import os
import tempfile
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from sdc_agents.common.config import load_config
from sdc_agents.toolsets.introspect import IntrospectToolset

TABLE = "sdc_agents_install_check"


async def run(url: str, statement: str) -> None:
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.execute(text(statement))
    await engine.dispose()


async def check(name: str, url: str, folder: Path) -> None:
    config = folder / f"{name}.yaml"
    config.write_text(f"""
sdcstudio: {{base_url: "https://sdcstudio.invalid", api_key: "unused"}}
datasources:
  {name}: {{type: sql, connection_string: "{url}"}}
cache: {{root: "{folder / name}"}}
audit: {{path: "{folder / name}.jsonl"}}
""")
    toolset = IntrospectToolset(config=load_config(str(config)))
    await run(url, f"CREATE TABLE {TABLE} (id integer PRIMARY KEY, status varchar(10) NOT NULL)")
    try:
        await run(url, f"INSERT INTO {TABLE} VALUES (1, 'open')")
        schema = await toolset.introspect_sql_schema(name, TABLE)
        rows = await toolset.introspect_sql(name, f"SELECT id, status FROM {TABLE}")
    finally:
        await run(url, f"DROP TABLE {TABLE}")
    found = [column["name"] for column in schema["tables"][0]["columns"]]
    if found != ["id", "status"] or "open" not in str(rows):
        raise SystemExit(f"{name}: read {found} and {rows}")
    print(f"{name}: read")


async def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        await check("sqlite", f"sqlite+aiosqlite:///{folder}/check.db", Path(folder))
        await check("postgres", os.environ["CHECK_POSTGRES"], Path(folder))


asyncio.run(main())
