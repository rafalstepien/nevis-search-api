"""Chunking is CPU work, so the upload runs it off the event loop's thread."""

import threading

import pytest

from nevis.domain import NewClient, NewDocument
from nevis.infrastructure import FakeDatabase, FakeEmbedder
from nevis.services.upload import service as upload_service
from nevis.services.upload.service import UploadService
from nevis.settings import DocumentSettings


async def test_chunking_runs_off_the_event_loop_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunking_threads: list[int] = []

    def recording_chunk_text(text: str) -> list[str]:
        chunking_threads.append(threading.get_ident())
        return [text]

    monkeypatch.setattr(upload_service, "chunk_text", recording_chunk_text)
    database = FakeDatabase()
    service = UploadService(
        database, FakeEmbedder(), DocumentSettings(max_characters=1000, max_size_kb=10)
    )
    client = await service.create_client(
        NewClient(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
            description=None,
            social_links=[],
        )
    )

    await service.create_document(
        client.id, NewDocument(title="Bill", content="Invoice INV-2024-0042.")
    )

    assert chunking_threads
    assert chunking_threads[0] != threading.get_ident()
