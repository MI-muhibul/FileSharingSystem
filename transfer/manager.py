"""Thread-safe coordinator for multiple simultaneous NetBridge file transfers."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hmac
from pathlib import Path
import socket
import threading
from typing import Any, Callable, Optional

from config.settings import AUTH_TOKEN, DOWNLOAD_DIR, MAX_ACTIVE_TRANSFERS, MAX_FILE_SIZE
from database.db_manager import DatabaseManager
from networking.protocol import (
    FrameType,
    MessageType,
    PROTOCOL_VERSION,
    ProtocolError,
    receive_frame,
    send_control_message,
)
from transfer import TransferCancelledError, TransferError, TransferStatus
from transfer.receiver import FileReceiver
from transfer.stats import TransferStats
from utils.logger import get_logger


@dataclass
class TransferState:
    """Independent per-transfer state tracked by TransferManager."""

    transfer_id: str
    client_id: str
    filename: str
    file_size: int
    bytes_received: int = 0
    status: TransferStatus = TransferStatus.PENDING
    filepath: Optional[Path] = None
    sha256: Optional[str] = None
    verification_status: Optional[str] = None
    error: Optional[str] = None
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    latest_stats: Optional[TransferStats] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe, JSON-serializable summary of this transfer."""
        return {
            "transfer_id": self.transfer_id,
            "client_id": self.client_id,
            "filename": self.filename,
            "file_size": self.file_size,
            "bytes_received": self.bytes_received,
            "status": self.status.value,
            "filepath": str(self.filepath) if self.filepath else None,
            "sha256": self.sha256,
            "verification_status": self.verification_status,
            "error": self.error,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "stats": self.latest_stats.to_dict() if self.latest_stats else None,
        }


class TransferManager:
    """Manages simultaneous file transfers across multiple connected clients safely."""

    def __init__(
        self,
        download_dir: Path | str = DOWNLOAD_DIR,
        db_manager: Optional[DatabaseManager] = None,
        on_stats: Optional[Callable[[TransferStats], None]] = None,
        max_file_size: int = MAX_FILE_SIZE,
        max_active_transfers: int = MAX_ACTIVE_TRANSFERS,
        auth_token: Optional[str] = AUTH_TOKEN,
    ) -> None:
        self.download_dir = Path(download_dir)
        self.db_manager = db_manager
        self.on_stats = on_stats
        self.max_file_size = max_file_size
        self.max_active_transfers = max_active_transfers
        self.auth_token = auth_token
        self.logger = get_logger("netbridge.transfer_manager")
        self._transfers_lock = threading.Lock()
        self._path_lock = threading.Lock()
        self._transfers: dict[str, TransferState] = {}

    def handle_client_session(
        self,
        client_id: str,
        client_sock: socket.socket,
        client_addr: tuple[str, int],
        shutdown_event: threading.Event,
    ) -> None:
        """Service framed control messages and file transfers for a single client thread."""
        active_transfer_id: Optional[str] = None
        authenticated = self.auth_token is None

        try:
            while not shutdown_event.is_set():
                try:
                    frame = receive_frame(client_sock)
                except socket.timeout:
                    continue
                except ConnectionError:
                    self.logger.info("Client [id=%s, addr=%s:%d] disconnected.", client_id, client_addr[0], client_addr[1])
                    break

                if frame.frame_type != FrameType.CONTROL or frame.control is None:
                    self._send_error_safely(client_sock, "UNEXPECTED_BINARY", "Binary frame outside active transfer.")
                    break

                msg = frame.control
                if msg.type == MessageType.CONNECT:
                    if self.auth_token is not None:
                        supplied = str(msg.payload.get("auth_token", ""))
                        if not hmac.compare_digest(supplied, self.auth_token):
                            self.logger.warning(
                                "Unauthorized CONNECT attempt [id=%s, addr=%s:%d].",
                                client_id,
                                client_addr[0],
                                client_addr[1],
                            )
                            self._send_error_safely(client_sock, "UNAUTHORIZED", "Invalid authentication token.")
                            break
                        authenticated = True
                    send_control_message(
                        client_sock,
                        MessageType.CLIENT_INFO,
                        {"client_id": client_id, "server_version": PROTOCOL_VERSION},
                    )
                elif msg.type == MessageType.FILE_OFFER:
                    if not authenticated:
                        self.logger.warning(
                            "Unauthenticated FILE_OFFER rejected [id=%s, addr=%s:%d].",
                            client_id,
                            client_addr[0],
                            client_addr[1],
                        )
                        self._send_error_safely(client_sock, "UNAUTHORIZED", "Authentication required before file transfer.")
                        break
                    active_transfer_id = str(msg.payload["transfer_id"])
                    self._handle_file_offer(client_id, client_sock, client_addr[0], msg)
                    active_transfer_id = None
                elif msg.type == MessageType.DISCONNECT:
                    self.logger.info("Client [id=%s] requested disconnect: %s", client_id, msg.payload.get("reason", ""))
                    break
                else:
                    self._send_error_safely(
                        client_sock,
                        "UNSUPPORTED_STATE_MESSAGE",
                        f"Unexpected message {msg.type.value} in idle session.",
                    )
        except ProtocolError as exc:
            self.logger.warning("Protocol error with client [id=%s]: %s", client_id, exc)
            self._send_error_safely(client_sock, "PROTOCOL_ERROR", str(exc))
        except OSError as exc:
            if not shutdown_event.is_set():
                self.logger.warning("Socket error with client [id=%s]: %s", client_id, exc)
        finally:
            if active_transfer_id is not None:
                self._mark_disconnected_if_active(active_transfer_id)

    def _handle_file_offer(
        self,
        client_id: str,
        client_sock: socket.socket,
        peer_ip: str,
        offer_msg: Any,
    ) -> None:
        """Register transfer state and stream the offered file in this worker thread."""
        transfer_id = str(offer_msg.payload["transfer_id"])
        filename = str(offer_msg.payload["filename"])
        file_size = int(offer_msg.payload["file_size"])

        state = TransferState(
            transfer_id=transfer_id,
            client_id=client_id,
            filename=filename,
            file_size=file_size,
            status=TransferStatus.IN_PROGRESS,
        )

        with self._transfers_lock:
            active_count = sum(
                1 for s in self._transfers.values()
                if s.status in {TransferStatus.PENDING, TransferStatus.IN_PROGRESS}
            )
            if active_count >= self.max_active_transfers:
                send_control_message(
                    client_sock,
                    MessageType.FILE_REJECT,
                    {"transfer_id": transfer_id, "reason": "Server busy: max active transfers reached."},
                )
                return
            if transfer_id in self._transfers:
                send_control_message(
                    client_sock,
                    MessageType.FILE_REJECT,
                    {"transfer_id": transfer_id, "reason": f"Duplicate transfer_id {transfer_id}"},
                )
                return
            self._transfers[transfer_id] = state

        def on_progress(bytes_received: int, _total: int) -> None:
            with self._transfers_lock:
                if transfer_id in self._transfers:
                    self._transfers[transfer_id].bytes_received = bytes_received

        def on_transfer_stats(stats: TransferStats) -> None:
            with self._transfers_lock:
                if transfer_id in self._transfers:
                    self._transfers[transfer_id].latest_stats = stats
            if self.on_stats is not None:
                self.on_stats(stats)

        receiver = FileReceiver(
            download_dir=self.download_dir,
            on_progress=on_progress,
            on_stats=on_transfer_stats,
            path_lock=self._path_lock,
            db_manager=self.db_manager,
            peer_ip=peer_ip,
            max_file_size=self.max_file_size,
        )

        try:
            result = receiver.receive_offered_file(client_sock, offer_msg, cancel_event=state.cancel_event)
            with self._transfers_lock:
                state.status = TransferStatus.COMPLETED
                state.bytes_received = result.file_size
                state.filepath = result.filepath
                state.sha256 = result.sha256
                state.verification_status = result.verification_status
                state.completed_at = datetime.now(timezone.utc).isoformat()
        except TransferCancelledError as exc:
            with self._transfers_lock:
                state.status = TransferStatus.CANCELLED
                state.error = str(exc)
                state.completed_at = datetime.now(timezone.utc).isoformat()
        except (TransferError, ProtocolError, OSError) as exc:
            with self._transfers_lock:
                if state.status != TransferStatus.CANCELLED:
                    state.status = TransferStatus.FAILED
                    state.verification_status = "FAILED"
                    state.error = str(exc)
                    state.completed_at = datetime.now(timezone.utc).isoformat()

    def _mark_disconnected_if_active(self, transfer_id: str) -> None:
        """Mark an in-progress transfer as FAILED if the client drops mid-session."""
        with self._transfers_lock:
            state = self._transfers.get(transfer_id)
            if state is not None and state.status == TransferStatus.IN_PROGRESS:
                state.status = TransferStatus.FAILED
                state.error = "Client disconnected during transfer"
                state.completed_at = datetime.now(timezone.utc).isoformat()

    def cancel_transfer(self, transfer_id: str) -> bool:
        """Request cancellation of an active transfer by transfer_id."""
        with self._transfers_lock:
            state = self._transfers.get(transfer_id)
            if state is None or state.status not in {TransferStatus.PENDING, TransferStatus.IN_PROGRESS}:
                return False
            state.cancel_event.set()
            state.status = TransferStatus.CANCELLED
            state.error = "Cancelled by server"
            return True

    def cancel_client_transfers(self, client_id: str) -> int:
        """Cancel all active transfers belonging to a specific client."""
        cancelled_count = 0
        with self._transfers_lock:
            for state in self._transfers.values():
                if state.client_id == client_id and state.status in {
                    TransferStatus.PENDING,
                    TransferStatus.IN_PROGRESS,
                }:
                    state.cancel_event.set()
                    state.status = TransferStatus.CANCELLED
                    state.error = "Cancelled by server"
                    cancelled_count += 1
        return cancelled_count

    def get_transfer_state(self, transfer_id: str) -> Optional[dict[str, Any]]:
        """Return a thread-safe snapshot of a specific transfer."""
        with self._transfers_lock:
            state = self._transfers.get(transfer_id)
            return state.to_snapshot() if state is not None else None

    def get_transfer_stats(self, transfer_id: str) -> Optional[TransferStats]:
        """Return the latest TransferStats snapshot for a specific transfer."""
        with self._transfers_lock:
            state = self._transfers.get(transfer_id)
            return state.latest_stats if state is not None else None

    def get_active_transfers(self) -> list[dict[str, Any]]:
        """Return snapshots of all currently pending or in-progress transfers."""
        with self._transfers_lock:
            return [
                state.to_snapshot()
                for state in self._transfers.values()
                if state.status in {TransferStatus.PENDING, TransferStatus.IN_PROGRESS}
            ]

    def get_all_transfers(self) -> list[dict[str, Any]]:
        """Return snapshots of all tracked transfers."""
        with self._transfers_lock:
            return [state.to_snapshot() for state in self._transfers.values()]

    @staticmethod
    def _send_error_safely(sock: socket.socket, code: str, message: str) -> None:
        """Send a best-effort FILE_ERROR frame."""
        try:
            send_control_message(sock, MessageType.FILE_ERROR, {"code": code, "message": message})
        except OSError:
            pass
