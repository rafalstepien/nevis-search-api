"""Checks that each test is isolated. Pytest runs tests in file order by default, so the
third test relies on the first two having written rows."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

INSERT_CLIENT = """
    INSERT INTO clients (first_name, last_name, email, social_links, search_text)
    VALUES ('Rafal', 'Stepien', 'rafal@example.com', '', 'rafalstepien')
"""


async def count_clients(conn: AsyncConnection) -> int:
    result = await conn.execute(text("SELECT count(*) FROM clients"))
    return result.scalar_one()


async def test_rows_written_during_a_test_are_visible_inside_that_test(
    connection: AsyncConnection,
) -> None:
    await connection.execute(text(INSERT_CLIENT))

    assert await count_clients(connection) == 1


async def test_commits_through_app_sessions_stay_inside_the_test(
    connection: AsyncConnection,
) -> None:
    # Same session setup as the `client` fixture: the app's commit is a savepoint release.
    async with AsyncSession(
        bind=connection, join_transaction_mode="create_savepoint"
    ) as session:
        await session.execute(text(INSERT_CLIENT))
        await session.commit()

    assert await count_clients(connection) == 1


async def test_rows_written_by_previous_tests_are_rolled_back(
    connection: AsyncConnection,
) -> None:
    assert await count_clients(connection) == 0


async def test_rows_are_not_committed_to_the_database(
    connection: AsyncConnection, engine: AsyncEngine
) -> None:
    await connection.execute(text(INSERT_CLIENT))

    async with engine.connect() as other:
        assert await count_clients(other) == 0
