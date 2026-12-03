"""File receiver implementation with collision-safe paths and SHA-256 verification."""

import hashlib
import os
from pathlib import Path
import shutil
import socket
import threading
from typing import Callable, Optional

from config.settings import DOWNLOAD_DIR, MAX_FILE_SIZE
from networking.protocol import (
    ControlMessage,
    FrameType,
    MessageType,
    ProtocolError,
    receive_frame,
    send_control_message,
)
from transfer import (
    TransferCancelledError,
    TransferError,
    TransferIncompleteError,
    TransferIntegrityError,
    TransferRejectedError,
    TransferResult,
    TransferSizeMismatchError,
    TransferStatus,
)
from transfer.checksum import VerificationReport, evaluate_integrity, verify_sha256
from transfer.stats import TransferStats, TransferStatsTracker
from utils.file_utils import ensure_within_directory, reserve_unique_part_filepath
from utils.logger import get_logger

from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from database.db_manager import DatabaseManager


class FileReceiver:
    """Receives chunked files over TCP, validates sizes/SHA-256, and prevents overwrites."""

    def __init__(
        self,
        download_dir: Path | str = DOWNLOAD_DIR,
        on_progress: Optional[Callable[[int, int], None]] = None,
        on_stats: Optional[Callable[[TransferStats], None]] = None,
        path_lock: Optional[threading.Lock] = None,
        db_manager: Optional["DatabaseManager"] = None,
        peer_ip: Optional[str] = None,
        max_file_size: int = MAX_FILE_SIZE,
    ) -> None:
        self.download_dir = Path(download_dir)
        self.on_progress = on_progress
        self.on_stats = on_stats
        self._path_lock = path_lock
        self._db_manager = db_manager
        self._peer_ip = peer_ip
        self.max_file_size = max_file_size
        self.logger = get_logger("netbridge.receiver")

    def receive_file(
        self,
        sock: socket.socket,
        cancel_event: Optional[threading.Event] = None,
    ) -> TransferResult:
        """Receive a single offered file from a connected sender."""
        offer = self._expect_control(sock, MessageType.FILE_OFFER)
        return self.receive_offered_file(sock, offer, cancel_event=cancel_event)

    def receive_offered_file(
        self,
        sock: socket.socket,
        offer: ControlMessage,
        cancel_event: Optional[threading.Event] = None,
    ) -> TransferResult:
        """Accept an already-parsed FILE_OFFER and stream chunks to a .part temp file."""
        if offer.type != MessageType.FILE_OFFER:
            raise ProtocolError(f"Expected FILE_OFFER, got {offer.type.value}")

        transfer_id = str(offer.payload["transfer_id"])
        raw_filename = str(offer.payload["filename"])
        expected_size = int(offer.payload["file_size"])
        expected_sha256 = str(offer.payload["sha256"])

        if expected_size < 0 or expected_size > self.max_file_size:
            reason = f"File size ({expected_size} bytes) exceeds limit ({self.max_file_size} bytes)."
            self._reject_offer_safely(sock, transfer_id, reason)
            raise TransferRejectedError(reason)

        self.download_dir.mkdir(parents=True, exist_ok=True)
        free_bytes = shutil.disk_usage(self.download_dir).free
        if expected_size > free_bytes:
            reason = f"Insufficient disk space ({free_bytes} bytes free) for {expected_size}-byte file."
            self._reject_offer_safely(sock, transfer_id, reason)
            raise TransferRejectedError(reason)

        if self._path_lock is not None:
            final_path, temp_path = reserve_unique_part_filepath(
                self.download_dir,
                raw_filename,
                lock=self._path_lock,
            )
        else:
            final_path, temp_path = reserve_unique_part_filepath(self.download_dir, raw_filename)

        self.logger.info(
            "Accepting file [id=%s, dest=%s, expected_size=%d bytes]",
            transfer_id,
            final_path.name,
            expected_size,
        )

        send_control_message(sock, MessageType.FILE_ACCEPT, {"transfer_id": transfer_id})

        start_msg = self._expect_control(sock, MessageType.FILE_START)
        if start_msg.payload.get("transfer_id") != transfer_id:
            raise ProtocolError("Mismatched transfer_id in FILE_START.")

        hasher = hashlib.sha256()
        bytes_received = 0
        completed = False
        tracker = TransferStatsTracker(
            transfer_id=transfer_id,
            filename=final_path.name,
            total_bytes=expected_size,
        )

        try:
            with temp_path.open("wb") as handle:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise TransferCancelledError(f"Transfer {transfer_id} cancelled.")

                    frame = receive_frame(sock)

                    if cancel_event is not None and cancel_event.is_set():
                        raise TransferCancelledError(f"Transfer {transfer_id} cancelled.")

                    if frame.frame_type == FrameType.BINARY and frame.binary_data is not None:
                        chunk = frame.binary_data
                        if bytes_received + len(chunk) > expected_size:
                            raise TransferSizeMismatchError(
                                f"Received bytes ({bytes_received + len(chunk)}) exceed declared size ({expected_size})."
                            )
                        handle.write(chunk)
                        hasher.update(chunk)
                        bytes_received += len(chunk)
                        if self.on_progress is not None:
                            self.on_progress(bytes_received, expected_size)
                        if self.on_stats is not None:
                            self.on_stats(tracker.update(bytes_received, TransferStatus.IN_PROGRESS))
                        continue

                    if frame.frame_type == FrameType.CONTROL and frame.control is not None:
                        ctrl = frame.control
                        if ctrl.type == MessageType.FILE_ERROR:
                            raise TransferIncompleteError(
                                f"Sender aborted transfer: {ctrl.payload.get('message', 'Unknown error')}"
                            )
                        if ctrl.type == MessageType.FILE_COMPLETE:
                            report = self._verify_completion(
                                sock,
                                ctrl,
                                transfer_id,
                                final_path.name,
                                expected_size,
                                bytes_received,
                                expected_sha256,
                                hasher.hexdigest(),
                            )
                            break
                        raise ProtocolError(f"Unexpected control message during transfer: {ctrl.type.value}")

            ensure_within_directory(self.download_dir, final_path)
            os.replace(temp_path, final_path)
            completed = True
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.COMPLETED))
        except TransferCancelledError as exc:
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.CANCELLED))
            self._send_error_safely(sock, "TRANSFER_CANCELLED", str(exc))
            raise
        except TransferIntegrityError:
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.FAILED))
            raise
        except (ConnectionError, TimeoutError, ProtocolError, OSError) as exc:
            if self.on_stats is not None:
                self.on_stats(tracker.finish(TransferStatus.FAILED))
            if isinstance(exc, TransferError):
                self._send_error_safely(sock, "TRANSFER_FAILED", str(exc))
                raise
            self._send_error_safely(sock, "RECEIVER_ERROR", str(exc))
            raise TransferIncompleteError(f"Incomplete transfer [id={transfer_id}]: {exc}") from exc
        finally:
            if not completed and temp_path.exists():
                try:
                    temp_path.unlink()
                    self.logger.warning("Deleted incomplete temp file: %s", temp_path.name)
                except OSError:
                    pass

        self.logger.info(
            "File received & verified [id=%s, path=%s, size=%d bytes, integrity=%s]",
            transfer_id,
            final_path,
            bytes_received,
            report.status,
        )
        return TransferResult(
            transfer_id=transfer_id,
            filename=final_path.name,
            filepath=final_path,
            file_size=bytes_received,
            sha256=hasher.hexdigest(),
            verification_status=report.status,
        )

    def _expect_control(self, sock: socket.socket, expected_type: MessageType) -> ControlMessage:
        """Read the next frame and ensure it is the expected ControlMessage type."""
        frame = receive_frame(sock)
        if frame.frame_type != FrameType.CONTROL or frame.control is None:
            raise ProtocolError(f"Expected {expected_type.value} control frame.")
        if frame.control.type == MessageType.FILE_ERROR:
            raise TransferIncompleteError(
                f"Peer reported error: {frame.control.payload.get('message', 'Unknown error')}"
            )
        if frame.control.type != expected_type:
            raise ProtocolError(f"Expected {expected_type.value}, got {frame.control.type.value}")
        return frame.control

    def _verify_completion(
        self,
        sock: socket.socket,
        complete_msg: ControlMessage,
        transfer_id: str,
        filename: str,
        expected_size: int,
        bytes_received: int,
        offer_sha256: str,
        computed_sha256: str,
    ) -> VerificationReport:
        """Validate transfer ID, received byte count, and SHA-256 digest, and report SUCCESS/FAILED."""
        if complete_msg.payload.get("transfer_id") != transfer_id:
            raise ProtocolError("Mismatched transfer_id in FILE_COMPLETE.")

        declared_total = int(complete_msg.payload["total_bytes"])
        if bytes_received != expected_size or bytes_received != declared_total:
            raise TransferSizeMismatchError(
                f"Size mismatch: expected {expected_size}, received {bytes_received}, declared {declared_total}."
            )

        complete_sha256 = str(complete_msg.payload["sha256"])
        report = evaluate_integrity(offer_sha256, computed_sha256)
        if not verify_sha256(complete_sha256, computed_sha256):
            report = VerificationReport(
                status="FAILED",
                expected_sha256=offer_sha256.lower(),
                actual_sha256=computed_sha256.lower(),
            )

        if self._db_manager is not None:
            self._db_manager.record_verification(
                transfer_id=transfer_id,
                filename=filename,
                file_size=bytes_received,
                expected_sha256=report.expected_sha256,
                actual_sha256=report.actual_sha256,
                verification_status=report.status,
                transfer_status="COMPLETED" if report.is_valid else "FAILED",
                peer_ip=self._peer_ip,
                error_message=None if report.is_valid else "SHA-256 integrity mismatch",
            )

        send_control_message(
            sock,
            MessageType.VERIFY_RESULT,
            {
                "transfer_id": transfer_id,
                "status": report.status,
                "expected_sha256": report.expected_sha256,
                "actual_sha256": report.actual_sha256,
            },
        )

        if not report.is_valid:
            self.logger.error(
                "SHA-256 integrity FAILED [id=%s, file=%s, expected=%s, actual=%s]",
                transfer_id,
                filename,
                report.expected_sha256[:12],
                report.actual_sha256[:12],
            )
            raise TransferIntegrityError("SHA-256 verification failed for received file.")

        return report

    def _reject_offer_safely(self, sock: socket.socket, transfer_id: str, reason: str) -> None:
        """Send FILE_REJECT without raising if the socket is already closed."""
        try:
            send_control_message(sock, MessageType.FILE_REJECT, {"transfer_id": transfer_id, "reason": reason})
        except OSError:
            pass

    def _send_error_safely(self, sock: socket.socket, code: str, message: str) -> None:
        """Best-effort FILE_ERROR notification to peer."""
        try:
            send_control_message(sock, MessageType.FILE_ERROR, {"code": code, "message": message})
        except OSError:
            pass
