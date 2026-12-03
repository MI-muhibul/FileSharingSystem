"""Streaming SHA-256 checksum helpers for NetBridge."""

from dataclasses import dataclass
import hashlib
import hmac
from pathlib import Path

from config.settings import CHUNK_SIZE


@dataclass(frozen=True)
class VerificationReport:
    """Result of comparing expected and actual SHA-256 digests."""

    status: str  # "SUCCESS" or "FAILED"
    expected_sha256: str
    actual_sha256: str

    @property
    def is_valid(self) -> bool:
        """Return True when the integrity check succeeded."""
        return self.status == "SUCCESS"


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


def evaluate_integrity(expected_hex: str, actual_hex: str) -> VerificationReport:
    """Evaluate SHA-256 match and return a SUCCESS or FAILED VerificationReport."""
    matched = verify_sha256(expected_hex, actual_hex)
    return VerificationReport(
        status="SUCCESS" if matched else "FAILED",
        expected_sha256=expected_hex.lower(),
        actual_sha256=actual_hex.lower(),
    )
