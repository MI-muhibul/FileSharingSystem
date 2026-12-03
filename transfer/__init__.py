"""NetBridge file transfer exceptions and result models."""

from dataclasses import dataclass
from pathlib import Path


class TransferError(Exception):
    """Base exception for NetBridge file transfer failures."""


class TransferRejectedError(TransferError):
    """Raised when the receiver rejects a file offer."""


class TransferIncompleteError(TransferError):
    """Raised when a transfer ends before all expected bytes are received."""


class TransferSizeMismatchError(TransferError):
    """Raised when received byte count does not match declared file size."""


class TransferIntegrityError(TransferError):
    """Raised when SHA-256 verification fails after transfer completion."""


class TransferCancelledError(TransferError):
    """Raised when an active transfer is cancelled."""


@dataclass(frozen=True)
class TransferResult:
    """Summary of a completed file transfer."""

    transfer_id: str
    filename: str
    filepath: Path
    file_size: int
    sha256: str
