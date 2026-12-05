"""Data passed between the API, the services and the ports."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class NewClient:
    first_name: str
    last_name: str
    email: str
    description: str | None = None
    social_links: list[str] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class Client(NewClient):
    id: int


@dataclass(frozen=True)
class NewDocument:
    title: str
    content: str


@dataclass(frozen=True)
class NewChunk:
    text: str
    embedding: list[float]


@dataclass(frozen=True, kw_only=True)
class Document(NewDocument):
    id: int
    client_id: int
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class ScoredDocument(Document):
    score: float  # reciprocal rank fusion score; higher is more relevant
