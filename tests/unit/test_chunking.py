"""Checks our splitter configuration (token limit, overlap, sentence boundaries), not
langchain's splitting algorithm."""

import itertools

import tiktoken

from nevis.services import MAX_CHUNK_TOKENS, chunk_text

ENCODING = tiktoken.get_encoding("cl100k_base")
SENTENCES = [
    f"Sentence number {i} talks about portfolio item {i} in some detail."
    for i in range(200)
]


def test_chunks_fit_the_token_limit_keep_sentences_whole_and_overlap() -> None:
    chunks = chunk_text(" ".join(SENTENCES))

    assert len(chunks) > 1
    assert all(len(ENCODING.encode(chunk)) <= MAX_CHUNK_TOKENS for chunk in chunks)
    assert all(any(sentence in chunk for chunk in chunks) for sentence in SENTENCES)
    for previous, current in itertools.pairwise(chunks):
        assert any(s in previous and s in current for s in SENTENCES)
