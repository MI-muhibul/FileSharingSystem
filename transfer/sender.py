"""File sender implementation for chunked TCP transfers."""

from pathlib import Path
import socket
import threading
from typing import Callable, Optional
import uuid

from config.settings import CHUNK_SIZE
from networking.client import close_socket_safely, create_tcp_connection
from networking.protocol import (
    FrameType,
    MessageType,
    PROTOCOL_VERSION,
    ProtocolError,
    receive_frame,
    send_binary_chunk,
    send_control_message,
)
from transfer import (
    TransferCancelledError,
    TransferError,
    TransferIntegrityError,
    TransferRejectedError,
    TransferResult,
    TransferStatus,
)
from transfer.checksum import compute_file_sha256
from transfer.stats import TransferStats, TransferStatsTracker
from utils.logger import get_logger


def select_file_dialog(title: str = "Select file to send") -> Optional[Path]:
    """Open a native file picker dialog, falling back to console input if unavailable."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        selected = filedialog.askopenfilename(title=title)
        root.destroy()
        return Path(selected) if selected else None
    except Exception:
        entered = input("Enter path to file to send (or blank to cancel): ").strip()
        return Path(entered) if entered else None


class FileSender:
    """Streams local files over a connected TCP socket using the NetBridge protocol."""

    def __init__(
        self,
        chunk_size: int = CHUNK_SIZE,
        on_progress: Optional[Callable[[int, int], None]] = None,
        on_stats: Optional[Callable[[TransferStats], None]] = None,
    ) -> None:
        if chunk_size <= 0 or chunk_size > CHUNK_SIZE:
            raise ValueError(f"chunk_size must be between 1 and {CHUNK_SIZE}, got {chunk_size}")
        self.chunk_size = chunk_size
        self.on_progress = on_progress
        self.on_stats = on_stats
        self.logger = get_logger("netbridge.sender")

    def send_file(
        self,
        sock: socket.socket,
        file_path: Path | str,
        cancel_event: Optional[threading.Event] = None,
    ) -> TransferResult:
        """Send a file to a connected peer in fixed-size binary chunks."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Source file does not exist or is not a file: {path}")

        transfer_id = uuid.uuid4().hex[:12]
        file_size = path.stat().st_size
        filename = path.name
        sha256_hex = compute_file_sha256(path, chunk_size=self.chunk_size)

        self.logger.info(
            "Offering file [id=%s, name=%s, size=%d bytes, sha256=%s...]",
            transfer_id,
            filename,
            file_size,
            sha256_hex[:12],
        )

        tracker = TransferStatsTracker(transfer_id=transfer_id, filename=filename, total_bytes=file_size)

        try:
            send_control_message(
                sock,
                MessageType.FILE_OFFER,
                {
                    "transfer_id": transfer_id,
                    "filename": filename,
                    "file_size": file_size,
                    "sha256": sha256_hex,
                },
            )

            self._wait_for_acceptance(sock, transfer_id)

            send_control_message(
                sock,
                MessageType.FILE_START,
                {"transfer_id": transfer_id, "chunk_size": self.chunk_size},
            )

            bytes_sent = self._stream_chunks(sock, path, file_size, tracker=tracker, cancel_event=cancel_event)

            send_control_message(
                sock,
                MessageType.FILE_COMPLETE,
                {
                    "transfer_id": transfer_id,
                    "total_bytes": bytes_sent,
                    "sha256": sha256_hex,
                },
            )
            verification_status = self._wait_for_verification(sock, transfer_id)
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.COMPLETED))
        except TransferCancelledError:
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.CANCELLED))
            raise
        except (TransferError, ProtocolError):
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.FAILED))
            raise
        except OSError as exc:
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.FAILED))
            self._send_error_safely(sock, "SENDER_IO_ERROR", str(exc))
            raise TransferError(f"File transfer failed due to I/O error: {exc}") from exc

        self.logger.info(
            "Transfer complete [id=%s, name=%s, sent=%d bytes, integrity=%s]",
            transfer_id,
            filename,
            bytes_sent,
            verification_status,
        )
        return TransferResult(
            transfer_id=transfer_id,
            filename=filename,
            filepath=path,
            file_size=bytes_sent,
            sha256=sha256_hex,
            verification_status=verification_status,
        )

    def _wait_for_acceptance(self, sock: socket.socket, transfer_id: str) -> None:
        """Wait for FILE_ACCEPT or FILE_REJECT from the receiver."""
        frame = receive_frame(sock)
        if frame.frame_type != FrameType.CONTROL or frame.control is None:
            raise ProtocolError("Expected control frame in response to FILE_OFFER.")

        msg = frame.control
        if msg.type == MessageType.FILE_REJECT:
            reason = msg.payload.get("reason", "Rejected by receiver")
            raise TransferRejectedError(f"Transfer {transfer_id} rejected: {reason}")
        if msg.type == MessageType.FILE_ERROR:
            raise TransferError(f"Receiver error: {msg.payload.get('message', 'Unknown error')}")
        if msg.type != MessageType.FILE_ACCEPT:
            raise ProtocolError(f"Unexpected response to FILE_OFFER: {msg.type.value}")
        if msg.payload.get("transfer_id") != transfer_id:
            raise ProtocolError("Mismatched transfer_id in FILE_ACCEPT.")

    def _wait_for_verification(self, sock: socket.socket, transfer_id: str) -> str:
        """Wait for VERIFY_RESULT from the receiver and raise on FAILED."""
        frame = receive_frame(sock)
        if frame.frame_type != FrameType.CONTROL or frame.control is None:
            raise ProtocolError("Expected control frame in response to FILE_COMPLETE.")

        msg = frame.control
        if msg.type == MessageType.FILE_ERROR:
            raise TransferError(f"Receiver error: {msg.payload.get('message', 'Unknown error')}")
        if msg.type != MessageType.VERIFY_RESULT:
            raise ProtocolError(f"Expected VERIFY_RESULT, got {msg.type.value}")
        if msg.payload.get("transfer_id") != transfer_id:
            raise ProtocolError("Mismatched transfer_id in VERIFY_RESULT.")

        status = str(msg.payload["status"])
        if status != "SUCCESS":
            raise TransferIntegrityError(
                f"Receiver reported integrity verification FAILED for transfer {transfer_id}."
            )
        return status

    def _stream_chunks(
        self,
        sock: socket.socket,
        path: Path,
        total_size: int,
        tracker: TransferStatsTracker,
        cancel_event: Optional[threading.Event] = None,
    ) -> int:
        """Read and transmit binary file chunks sequentially."""
        bytes_sent = 0
        with path.open("rb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    self._send_error_safely(sock, "TRANSFER_CANCELLED", "Transfer cancelled by sender.")
                    raise TransferCancelledError("Transfer cancelled by sender.")
                chunk = handle.read(self.chunk_size)
                if not chunk:
                    break
                send_binary_chunk(sock, chunk)
                bytes_sent += len(chunk)
                if self.on_progress is not None:
                    self.on_progress(bytes_sent, total_size)
                if self.on_stats is not None:
                    self.on_stats(tracker.update(bytes_sent, TransferStatus.IN_PROGRESS))
        return bytes_sent

    def _send_error_safely(self, sock: socket.socket, code: str, message: str) -> None:
        """Best-effort notification to peer when a local error aborts the transfer."""
        try:
            send_control_message(sock, MessageType.FILE_ERROR, {"code": code, "message": message})
        except OSError:
            pass


def send_file_to_endpoint(
    host: str,
    port: int,
    file_path: Path | str,
    client_name: str = "NetBridge-GUI",
    on_stats: Optional[Callable[[TransferStats], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> TransferResult:
    """Connect to a NetBridge server, perform handshake, send a file, and disconnect."""
    sock = create_tcp_connection(host, port, timeout=10.0)
    sock.settimeout(30.0)
    try:
        send_control_message(
            sock,
            MessageType.CONNECT,
            {"client_name": client_name, "protocol_version": PROTOCOL_VERSION},
        )
        info = receive_frame(sock)
        if info.frame_type != FrameType.CONTROL or info.control is None or info.control.type != MessageType.CLIENT_INFO:
            raise ProtocolError("Expected CLIENT_INFO handshake response from server.")

        sender = FileSender(on_stats=on_stats)
        result = sender.send_file(sock, file_path, cancel_event=cancel_event)

        try:
            send_control_message(sock, MessageType.DISCONNECT, {"reason": "transfer_complete"})
        except OSError:
            pass
        return result
    finally:
        close_socket_safely(sock)
