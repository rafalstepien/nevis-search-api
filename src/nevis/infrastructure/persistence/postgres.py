import json
from collections.abc import Callable

from sqlalchemy import exists, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from nevis.domain import Client, Document, NewChunk, NewClient, NewDocument
from nevis.infrastructure.persistence import models
from nevis.ports import DatabaseUnavailableError, DuplicateEmailError


class PostgresDatabase:
    """Database port backed by PostgreSQL through SQLAlchemy async sessions.

    Takes a session factory rather than an engine so tests can point sessions at a
    connection that is wrapped in a transaction.
    """

    def __init__(self, session_factory: Callable[[], AsyncSession]) -> None:
        self._session_factory = session_factory

    async def ping(self) -> None:
        try:
            async with self._session_factory() as session:
                await session.execute(text("SELECT 1"))
        except (OSError, SQLAlchemyError) as exc:
            raise DatabaseUnavailableError("postgres is unreachable") from exc

    async def create_client(self, new_client: NewClient, search_text: str) -> Client:
        row = models.Client(
            first_name=new_client.first_name,
            last_name=new_client.last_name,
            email=new_client.email,
            description=new_client.description,
            social_links=json.dumps(new_client.social_links),
            search_text=search_text,
        )
        async with self._session_factory() as session:
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as exc:
                if "uq_clients_email" in str(exc.orig):
                    raise DuplicateEmailError(new_client.email) from exc
                raise
            # Read before commit: commit may expire the row's attributes.
            client = _to_client(row)
            await session.commit()
        return client

    async def search_clients(self, normalized_query: str, limit: int) -> list[Client]:
        # The query is [a-z0-9] only, so it holds no LIKE wildcards to escape.
        # Names lead search_text, so an earlier match is a better one: name matches
        # rank above email, description and link matches. Among equal positions the
        # shorter name is the closer match ("john" ranks John Doe above Johnny Smith).
        statement = (
            select(models.Client)
            .where(models.Client.search_text.ilike(f"%{normalized_query}%"))
            .order_by(
                func.strpos(models.Client.search_text, normalized_query),
                func.length(models.Client.first_name)
                + func.length(models.Client.last_name),
                models.Client.id,
            )
            .limit(limit)
        )
        async with self._session_factory() as session:
            rows = (await session.scalars(statement)).all()
        return [_to_client(row) for row in rows]

    async def client_exists(self, client_id: int) -> bool:
        async with self._session_factory() as session:
            return bool(
                await session.scalar(
                    select(exists().where(models.Client.id == client_id))
                )
            )

    async def create_document(
        self, client_id: int, new_document: NewDocument, chunks: list[NewChunk]
    ) -> Document:
        row = models.Document(
            client_id=client_id, title=new_document.title, content=new_document.content
        )
        async with self._session_factory() as session:
            session.add(row)
            await session.flush()
            session.add_all(
                models.Chunk(
                    document_id=row.id,
                    chunk_id=index,
                    chunk_text=chunk.text,
                    document_title=new_document.title,
                    embedding=chunk.embedding,
                )
                for index, chunk in enumerate(chunks)
            )
            # Loads the server-generated created_at; read before commit expires the row.
            await session.refresh(row)
            document = Document(
                id=row.id,
                client_id=row.client_id,
                title=row.title,
                content=row.content,
                created_at=row.created_at,
            )
            await session.commit()
        return document

    async def keyword_search(self, query: str, limit: int) -> list[int]:
        tsquery = func.plainto_tsquery("simple", query)
        # Ranked per document, by its best chunk: ranking chunks would let one long
        # document fill every slot of the limit.
        statement = (
            select(models.Chunk.document_id)
            .where(models.Chunk.tsv.op("@@")(tsquery))
            .group_by(models.Chunk.document_id)
            .order_by(
                func.max(func.ts_rank(models.Chunk.tsv, tsquery)).desc(),
                models.Chunk.document_id,
            )
            .limit(limit)
        )
        async with self._session_factory() as session:
            return list((await session.scalars(statement)).all())

    async def semantic_search(
        self, embedding: list[float], limit: int
    ) -> list[tuple[int, float]]:
        # Ranked per document, by its nearest chunk, for the same reason as keyword
        # search. shortcut: GROUP BY keeps Postgres off the HNSW index, so this is an
        # exact scan over every chunk: fast enough up to roughly a million chunks.
        # Past that, take the nearest chunks in a subquery that the index serves (with
        # hnsw.iterative_scan, so ef_search does not cap it) and group those.
        similarity = func.max(
            1 - models.Chunk.embedding.cosine_distance(embedding)
        ).label("similarity")
        statement = (
            select(models.Chunk.document_id, similarity)
            .group_by(models.Chunk.document_id)
            .order_by(similarity.desc(), models.Chunk.document_id)
            .limit(limit)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return [(document_id, float(similarity)) for document_id, similarity in rows]

    async def get_documents(self, ids: list[int]) -> list[Document]:
        statement = select(models.Document).where(models.Document.id.in_(ids))
        async with self._session_factory() as session:
            rows = {row.id: row for row in (await session.scalars(statement)).all()}
        return [
            Document(
                id=row.id,
                client_id=row.client_id,
                title=row.title,
                content=row.content,
                created_at=row.created_at,
            )
            for row in (rows[id] for id in ids)
        ]


def _to_client(row: models.Client) -> Client:
    return Client(
        id=row.id,
        first_name=row.first_name,
        last_name=row.last_name,
        email=row.email,
        description=row.description,
        social_links=json.loads(row.social_links),
    )
