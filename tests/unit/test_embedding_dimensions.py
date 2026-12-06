import pytest

from nevis.infrastructure import check_embedding_dimensions
from nevis.infrastructure.persistence.models import EMBEDDING_DIMENSIONS


def test_matching_dimensions_pass() -> None:
    check_embedding_dimensions(EMBEDDING_DIMENSIONS)


def test_other_dimensions_fail_at_startup_with_the_cause() -> None:
    with pytest.raises(RuntimeError, match="chunks.embedding column holds 1536"):
        check_embedding_dimensions(512)
