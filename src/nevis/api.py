"""HTTP layer: validates requests, converts them to service DTOs and maps service errors
to status codes. No business logic here."""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field

from nevis.domain import Client, Document, NewClient, NewDocument, ScoredDocument
from nevis.ports import (
    Cache,
    Database,
    DatabaseUnavailableError,
    DuplicateEmailError,
    Embedder,
    EmbedderRejectedError,
    EmbedderUnavailableError,
)
from nevis.services import (
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    MIN_QUERY_LENGTH,
    ClientNotFoundError,
    DocumentTooLargeError,
    QueryTooShortError,
    SearchService,
    UploadService,
)
from nevis.settings import DocumentSettings


class CreateClientRequest(BaseModel):
    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    email: EmailStr
    description: str | None = None
    social_links: list[str] = []


MAX_TITLE_CHARACTERS = 300


class CreateDocumentRequest(BaseModel):
    # The title is embedded with every chunk, so its length counts once per chunk
    # toward the embedder's per-request token limit.
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARACTERS, pattern=r"\S")
    content: str = Field(min_length=1, pattern=r"\S")


@dataclass(frozen=True, kw_only=True)
class ClientResult(Client):
    type: Literal["client"] = "client"


@dataclass(frozen=True, kw_only=True)
class DocumentResult(ScoredDocument):
    type: Literal["document"] = "document"


SearchResult = Annotated[ClientResult | DocumentResult, Field(discriminator="type")]


def create_app(
    embedder: Embedder,
    cache: Cache,
    database: Database,
    document_settings: DocumentSettings,
) -> FastAPI:
    app = FastAPI(title="Nevis Search API", version="0.1.0")
    app.include_router(build_router(embedder, cache, database, document_settings))
    return app


def build_router(
    embedder: Embedder,
    cache: Cache,
    database: Database,
    document_settings: DocumentSettings,
) -> APIRouter:
    upload_service = UploadService(database, embedder, document_settings)
    search_service = SearchService(database, embedder, cache)
    router = APIRouter()

    @router.get("/health")
    async def health() -> JSONResponse:
        try:
            await database.ping()
        except DatabaseUnavailableError:
            return JSONResponse(
                {"status": "unavailable", "database": "down"},
                status_code=503,
            )
        return JSONResponse({"status": "ok", "database": "ok"})

    @router.post("/clients", status_code=201, response_model=Client)
    async def create_client(body: CreateClientRequest) -> Client:
        try:
            return await upload_service.create_client(NewClient(**body.model_dump()))
        except DuplicateEmailError:
            raise HTTPException(
                status_code=409, detail="a client with this email already exists"
            )

    @router.post(
        "/clients/{client_id}/documents", status_code=201, response_model=Document
    )
    async def create_document(client_id: int, body: CreateDocumentRequest) -> Document:
        try:
            return await upload_service.create_document(
                client_id, NewDocument(**body.model_dump())
            )
        except DocumentTooLargeError as exc:
            raise HTTPException(status_code=413, detail=str(exc))
        except ClientNotFoundError:
            raise HTTPException(status_code=404, detail="client not found")
        except EmbedderUnavailableError:
            raise HTTPException(
                status_code=503,
                detail="embedding provider is unavailable, try again later",
            )
        except EmbedderRejectedError:
            raise HTTPException(
                status_code=502, detail="embedding provider rejected the request"
            )

    @router.get("/search", response_model=list[SearchResult])
    async def search(
        q: str = Query(min_length=MIN_QUERY_LENGTH),
        type: Literal["client", "document"] | None = Query(
            None, description="Search one entity type only; omit to search both"
        ),
        limit: int = Query(
            DEFAULT_SEARCH_LIMIT,
            ge=1,
            le=MAX_SEARCH_LIMIT,
            description="Maximum results per entity type",
        ),
    ) -> list[ClientResult | DocumentResult]:
        # Clients first, then documents: their relevance scores are not comparable.
        # Sequential on purpose: the client query takes a few ms, and running it beside
        # the document search would hold a second pool connection per request and
        # start an embedding call even when the client half rejects a short query.
        results: list[ClientResult | DocumentResult] = []
        if type in (None, "client"):
            try:
                clients = await search_service.search_clients(q, limit)
            except QueryTooShortError as exc:
                raise HTTPException(status_code=422, detail=str(exc))
            results += [ClientResult(**vars(c)) for c in clients]
        if type in (None, "document"):
            documents = await search_service.search_documents(q, limit)
            results += [DocumentResult(**vars(d)) for d in documents]
        return results

    return router
