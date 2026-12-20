"""Política versionada aplicada antes da codificação semântica."""

from copy import deepcopy


NORMALIZATION_SPEC_VERSION = 1
NORMALIZATION_SPEC = {
    "version": NORMALIZATION_SPEC_VERSION,
    "text": {
        "null_as_empty": True,
        "case": "upper",
        "unicode": "unchanged",
        "whitespace": "unchanged",
    },
    "vector": {"l2_normalized": False},
}


def normalization_spec() -> dict:
    return deepcopy(NORMALIZATION_SPEC)


def normalize_embedding_text(value) -> str:
    return "" if value is None else str(value).upper()


def normalize_embedding_texts(values) -> list[str]:
    return [normalize_embedding_text(value) for value in values]
