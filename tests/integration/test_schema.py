from typing import Any

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from nevis.infrastructure import Base


async def test_pgvector_and_pg_trgm_extensions_are_installed(
    connection: AsyncConnection,
) -> None:
    result = await connection.execute(
        text(
            "SELECT string_agg(extname, ',' ORDER BY extname) FROM pg_extension "
            "WHERE extname IN ('vector', 'pg_trgm')"
        )
    )

    assert result.scalar_one() == "pg_trgm,vector"


async def test_migrated_schema_matches_orm_models(connection: AsyncConnection) -> None:
    differences = await connection.run_sync(_diff_against_models)

    assert differences == []


def _diff_against_models(sync_conn: Connection) -> list[Any]:
    return compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)
