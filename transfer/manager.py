"""Thread-safe manager for concurrent NetBridge file transfers."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import threading
from typing import Any, Optional

from utils.logger import get_logger


class TransferState(str, Enum):
    """Lifecycle states of an individual file transfer."""

    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


@dataclass
class TransferSession:
    """Isolated state for a single active or finished file transfer."""

    transfer_id: str
    client_id: str
    filename: str
    expected_size: int
    bytes_received: int = 0
    state: TransferState = TransferState.IN_PROGRESS
    cancel_event: threading.Event = field(default_factory=threading.Event)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: Optional[str] = None
    error: Optional[str] = None

    def to_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe dictionary copy of this transfer's state."""
        return {
            "transfer_id": self.transfer_id,
            "client_id": self.client_id,
            "filename": self.filename,
            "expected_size": self.expected_size,
            "bytes_received": self.bytes_received,
            "state": self.state.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
        }


class TransferManager:
    """Tracks independent concurrent transfers across multiple connected clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._transfers: dict[str, TransferSession] = {}
        self.logger = get_logger("netbridge.transfer_manager")

    def start_transfer(
        self,
        transfer_id: str,
        client_id: str,
        filename: str,
        expected_size: int,
    ) -> TransferSession:
        """Register a new transfer session and return its isolated state."""
        with self._lock:
            existing = self._transfers.get(transfer_id)
            if existing is not None and existing.state == TransferState.IN_PROGRESS:
                raise ValueError(f"Transfer ID {transfer_id!r} is already active.")

            session = TransferSession(
                transfer_id=transfer_id,
                client_id=client_id,
                filename=filename,
                expected_size=expected_size,
            )
            self._transfers[transfer_id] = session

        self.logger.info(
            "Started transfer [id=%s, client=%s, file=%s, size=%d]",
            transfer_id,
            client_id,
            filename,
            expected_size,
        )
        return session

    def update_progress(self, transfer_id: str, bytes_received: int) -> None:
        """Update received byte count for an active transfer."""
        with self._lock:
            session = self._transfers.get(transfer_id)
            if session is not None and session.state == TransferState.IN_PROGRESS:
                session.bytes_received = bytes_received

    def complete_transfer(self, transfer_id: str) -> None:
        """Mark a transfer as COMPLETED."""
        with self._lock:
            session = self._transfers.get(transfer_id)
            if session is None:
                return
            session.bytes_received = session.expected_size
            session.state = TransferState.COMPLETED
            session.finished_at = datetime.now(timezone.utc).isoformat()

        self.logger.info("Completed transfer [id=%s]", transfer_id)

    def fail_transfer(self, transfer_id: str, reason: str) -> None:
        """Mark a transfer as FAILED unless it was already cancelled."""
        with self._lock:
            session = self._transfers.get(transfer_id)
            if session is None:
                return
            if session.state == TransferState.CANCELLED:
                return
            session.state = TransferState.FAILED
            session.error = reason
            session.finished_at = datetime.now(timezone.utc).isoformat()

        self.logger.warning("Failed transfer [id=%s]: %s", transfer_id, reason)

    def cancel_transfer(self, transfer_id: str, reason: str = "Cancelled by user") -> bool:
        """Signal cancellation for an active transfer. Returns True if cancelled."""
        with self._lock:
            session = self._transfers.get(transfer_id)
            if session is None or session.state != TransferState.IN_PROGRESS:
                return False
            session.cancel_event.set()
            session.state = TransferState.CANCELLED
            session.error = reason
            session.finished_at = datetime.now(timezone.utc).isoformat()

        self.logger.info("Cancelled transfer [id=%s]: %s", transfer_id, reason)
        return True

    def fail_client_transfers(self, client_id: str, reason: str = "Client disconnected") -> int:
        """Abort all in-progress transfers belonging to a disconnected client."""
        affected = 0
        with self._lock:
            for session in self._transfers.values():
                if session.client_id == client_id and session.state == TransferState.IN_PROGRESS:
                    session.cancel_event.set()
                    session.state = TransferState.FAILED
                    session.error = reason
                    session.finished_at = datetime.now(timezone.utc).isoformat()
                    affected += 1

        if affected:
            self.logger.warning(
                "Aborted %d active transfer(s) for disconnected client [id=%s]: %s",
                affected,
                client_id,
                reason,
            )
        return affected

    def cancel_all(self, reason: str = "Server shutting down") -> int:
        """Cancel all in-progress transfers during server shutdown."""
        cancelled = 0
        with self._lock:
            for session in self._transfers.values():
                if session.state == TransferState.IN_PROGRESS:
                    session.cancel_event.set()
                    session.state = TransferState.CANCELLED
                    session.error = reason
                    session.finished_at = datetime.now(timezone.utc).isoformat()
                    cancelled += 1
        return cancelled

    def get_transfer(self, transfer_id: str) -> Optional[dict[str, Any]]:
        """Return a thread-safe snapshot for a specific transfer ID."""
        with self._lock:
            session = self._transfers.get(transfer_id)
            return session.to_snapshot() if session is not None else None

    def get_transfers(self, active_only: bool = False) -> list[dict[str, Any]]:
        """Return thread-safe snapshots of all tracked transfers."""
        with self._lock:
            sessions = self._transfers.values()
            if active_only:
                return [s.to_snapshot() for s in sessions if s.state == TransferState.IN_PROGRESS]
            return [s.to_snapshot() for s in sessions]
