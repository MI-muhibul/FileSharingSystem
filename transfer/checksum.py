"""Streaming SHA-256 checksum helpers for NetBridge."""

import hashlib
import hmac
from pathlib import Path

from config.settings import CHUNK_SIZE


def compute_file_sha256(file_path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Compute the lowercase hex SHA-256 digest of a file without loading it into RAM."""
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be positive, got {chunk_size}")

    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_sha256(expected_hex: str, actual_hex: str) -> bool:
    """Compare two hex SHA-256 digests in constant time."""
    return hmac.compare_digest(expected_hex.lower(), actual_hex.lower())
