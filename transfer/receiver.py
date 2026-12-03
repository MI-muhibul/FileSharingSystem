"""File receiver implementation with collision-safe paths and SHA-256 verification."""

import hashlib
import os
from pathlib import Path
import socket
import threading
from typing import Callable, Optional

from config.settings import DOWNLOAD_DIR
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
    TransferResult,
    TransferSizeMismatchError,
)
from transfer.checksum import verify_sha256
from utils.file_utils import reserve_unique_part_filepath
from utils.logger import get_logger


class FileReceiver:
    """Receives chunked files over TCP, validates sizes/SHA-256, and prevents overwrites."""

    def __init__(
        self,
        download_dir: Path | str = DOWNLOAD_DIR,
        on_progress: Optional[Callable[[int, int], None]] = None,
        path_lock: Optional[threading.Lock] = None,
    ) -> None:
        self.download_dir = Path(download_dir)
        self.on_progress = on_progress
        self._path_lock = path_lock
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
                        continue

                    if frame.frame_type == FrameType.CONTROL and frame.control is not None:
                        ctrl = frame.control
                        if ctrl.type == MessageType.FILE_ERROR:
                            raise TransferIncompleteError(
                                f"Sender aborted transfer: {ctrl.payload.get('message', 'Unknown error')}"
                            )
                        if ctrl.type == MessageType.FILE_COMPLETE:
                            self._verify_completion(
                                ctrl,
                                transfer_id,
                                expected_size,
                                bytes_received,
                                expected_sha256,
                                hasher.hexdigest(),
                            )
                            break
                        raise ProtocolError(f"Unexpected control message during transfer: {ctrl.type.value}")

            os.replace(temp_path, final_path)
            completed = True
        except TransferCancelledError as exc:
            self._send_error_safely(sock, "TRANSFER_CANCELLED", str(exc))
            raise
        except (ConnectionError, TimeoutError, ProtocolError, OSError) as exc:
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
            "File received & verified [id=%s, path=%s, size=%d bytes]",
            transfer_id,
            final_path,
            bytes_received,
        )
        return TransferResult(
            transfer_id=transfer_id,
            filename=final_path.name,
            filepath=final_path,
            file_size=bytes_received,
            sha256=hasher.hexdigest(),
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
        complete_msg: ControlMessage,
        transfer_id: str,
        expected_size: int,
        bytes_received: int,
        offer_sha256: str,
        computed_sha256: str,
    ) -> None:
        """Validate transfer ID, received byte count, and SHA-256 digest."""
        if complete_msg.payload.get("transfer_id") != transfer_id:
            raise ProtocolError("Mismatched transfer_id in FILE_COMPLETE.")

        declared_total = int(complete_msg.payload["total_bytes"])
        if bytes_received != expected_size or bytes_received != declared_total:
            raise TransferSizeMismatchError(
                f"Size mismatch: expected {expected_size}, received {bytes_received}, declared {declared_total}."
            )

        complete_sha256 = str(complete_msg.payload["sha256"])
        if not verify_sha256(offer_sha256, computed_sha256) or not verify_sha256(
            complete_sha256, computed_sha256
        ):
            raise TransferIntegrityError("SHA-256 verification failed for received file.")

    def _send_error_safely(self, sock: socket.socket, code: str, message: str) -> None:
        """Best-effort FILE_ERROR notification to peer."""
        try:
            send_control_message(sock, MessageType.FILE_ERROR, {"code": code, "message": message})
        except OSError:
            pass
