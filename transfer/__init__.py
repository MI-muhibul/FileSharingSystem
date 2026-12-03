"""NetBridge file transfer exceptions, statuses, and result models."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class TransferStatus(str, Enum):
    """Lifecycle states of an individual file transfer."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class TransferError(Exception):
    """Base exception for NetBridge file transfer failures."""


class TransferRejectedError(TransferError):
    """Raised when the receiver rejects a file offer."""


class TransferCancelledError(TransferError):
    """Raised when a transfer is cancelled by the user or server."""


class TransferIncompleteError(TransferError):
    """Raised when a transfer ends before all expected bytes are received."""


class TransferSizeMismatchError(TransferError):
    """Raised when received byte count does not match declared file size."""


class TransferIntegrityError(TransferError):
    """Raised when SHA-256 verification fails after transfer completion."""


@dataclass(frozen=True)
class TransferResult:
    """Summary of a completed file transfer."""

    transfer_id: str
    filename: str
    filepath: Path
    file_size: int
    sha256: str
    verification_status: str = "SUCCESS"
