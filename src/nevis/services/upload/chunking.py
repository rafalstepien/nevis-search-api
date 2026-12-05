"""Splits document content into overlapping chunks, preferring paragraph, then line, then
sentence boundaries. Sizes are counted in tokens of cl100k_base, the encoding of
text-embedding-3-small."""

from langchain_text_splitters import RecursiveCharacterTextSplitter

MAX_CHUNK_TOKENS = 400
OVERLAP_TOKENS = 60  # 15% of MAX_CHUNK_TOKENS

_SPLITTER = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
    encoding_name="cl100k_base",
    chunk_size=MAX_CHUNK_TOKENS,
    chunk_overlap=OVERLAP_TOKENS,
    separators=["\n\n", "\n", ". ", "! ", "? ", " ", ""],
    keep_separator="end",
)


def chunk_text(text: str) -> list[str]:
    return _SPLITTER.split_text(text)
