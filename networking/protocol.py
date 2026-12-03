"""NetBridge application-level framing and JSON control protocol over TCP."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, IntEnum
import json
import socket
import struct
from typing import Any, Optional

from config.settings import CHUNK_SIZE, MAX_HEADER_SIZE
from networking.client import recv_exact, send_all

# 5-byte fixed header: 4-byte unsigned big-endian length + 1-byte frame type
HEADER_STRUCT = struct.Struct("!IB")
HEADER_SIZE = HEADER_STRUCT.size
PROTOCOL_VERSION = "1.0"


class FrameType(IntEnum):
    """Wire-level frame types separating JSON control from raw binary data."""

    CONTROL = 0x01
    BINARY = 0x02


class MessageType(str, Enum):
    """Supported NetBridge JSON control message types."""

    CONNECT = "CONNECT"
    CLIENT_INFO = "CLIENT_INFO"
    FILE_OFFER = "FILE_OFFER"
    FILE_ACCEPT = "FILE_ACCEPT"
    FILE_REJECT = "FILE_REJECT"
    FILE_START = "FILE_START"
    FILE_CHUNK = "FILE_CHUNK"
    FILE_COMPLETE = "FILE_COMPLETE"
    VERIFY_RESULT = "VERIFY_RESULT"
    FILE_ERROR = "FILE_ERROR"
    DISCONNECT = "DISCONNECT"


REQUIRED_PAYLOAD_FIELDS: dict[MessageType, tuple[str, ...]] = {
    MessageType.CONNECT: ("client_name", "protocol_version"),
    MessageType.CLIENT_INFO: ("client_id", "server_version"),
    MessageType.FILE_OFFER: ("transfer_id", "filename", "file_size", "sha256"),
    MessageType.FILE_ACCEPT: ("transfer_id",),
    MessageType.FILE_REJECT: ("transfer_id", "reason"),
    MessageType.FILE_START: ("transfer_id", "chunk_size"),
    MessageType.FILE_CHUNK: ("transfer_id", "chunk_index", "chunk_size"),
    MessageType.FILE_COMPLETE: ("transfer_id", "total_bytes", "sha256"),
    MessageType.VERIFY_RESULT: ("transfer_id", "status", "expected_sha256", "actual_sha256"),
    MessageType.FILE_ERROR: ("code", "message"),
    MessageType.DISCONNECT: ("reason",),
}


class ProtocolError(Exception):
    """Base exception for NetBridge protocol and framing errors."""


class MalformedMessageError(ProtocolError):
    """Raised when a control message has invalid JSON or fails schema validation."""


class FrameTooLargeError(ProtocolError):
    """Raised when an incoming frame exceeds configured size limits."""


class UnknownFrameTypeError(ProtocolError):
    """Raised when a frame header specifies an unsupported frame type."""


@dataclass(frozen=True)
class ControlMessage:
    """Validated JSON control message."""

    type: MessageType
    payload: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize message to a JSON-compatible dictionary."""
        return {
            "type": self.type.value,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }

    def to_bytes(self) -> bytes:
        """Encode message as UTF-8 JSON bytes and enforce MAX_HEADER_SIZE."""
        raw = json.dumps(self.to_dict(), separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_HEADER_SIZE:
            raise FrameTooLargeError(
                f"Control message size ({len(raw)} bytes) exceeds MAX_HEADER_SIZE ({MAX_HEADER_SIZE})."
            )
        return raw


@dataclass(frozen=True)
class Frame:
    """Decoded wire frame containing either a ControlMessage or raw binary bytes."""

    frame_type: FrameType
    control: Optional[ControlMessage] = None
    binary_data: Optional[bytes] = None


def validate_control_dict(data: Any) -> ControlMessage:
    """Validate a decoded JSON object against the NetBridge control message schema."""
    if not isinstance(data, dict):
        raise MalformedMessageError("Control message root must be a JSON object.")

    raw_type = data.get("type")
    if not isinstance(raw_type, str):
        raise MalformedMessageError("Control message missing string 'type' field.")

    try:
        msg_type = MessageType(raw_type)
    except ValueError as exc:
        raise MalformedMessageError(f"Unsupported control message type: {raw_type!r}") from exc

    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise MalformedMessageError(f"Message {msg_type.value} 'payload' must be a JSON object.")

    required = REQUIRED_PAYLOAD_FIELDS[msg_type]
    missing = [key for key in required if key not in payload]
    if missing:
        raise MalformedMessageError(
            f"Message {msg_type.value} missing required payload fields: {', '.join(missing)}"
        )

    _validate_field_constraints(msg_type, payload)

    timestamp = data.get("timestamp")
    if timestamp is not None and not isinstance(timestamp, str):
        raise MalformedMessageError("Optional 'timestamp' field must be a string.")

    return ControlMessage(
        type=msg_type,
        payload=payload,
        timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
    )


def _validate_field_constraints(msg_type: MessageType, payload: dict[str, Any]) -> None:
    """Validate type and range constraints for numeric and identifier fields."""
    if "transfer_id" in payload:
        tid = payload["transfer_id"]
        if not isinstance(tid, str) or not tid.strip() or len(tid) > 64:
            raise MalformedMessageError("'transfer_id' must be a non-empty string (<= 64 chars).")

    if msg_type == MessageType.FILE_OFFER:
        fname = payload["filename"]
        if not isinstance(fname, str) or not fname.strip() or "\x00" in fname or len(fname) > 255:
            raise MalformedMessageError("FILE_OFFER 'filename' is invalid or exceeds 255 chars.")
        if isinstance(payload["file_size"], bool) or not isinstance(payload["file_size"], int) or payload["file_size"] < 0:
            raise MalformedMessageError("FILE_OFFER 'file_size' must be a non-negative integer.")
        if not isinstance(payload["sha256"], str) or len(payload["sha256"]) != 64:
            raise MalformedMessageError("FILE_OFFER 'sha256' must be a 64-char hex string.")
    elif msg_type == MessageType.FILE_START:
        if not isinstance(payload["chunk_size"], int) or payload["chunk_size"] <= 0:
            raise MalformedMessageError("FILE_START 'chunk_size' must be a positive integer.")
    elif msg_type == MessageType.FILE_COMPLETE:
        if not isinstance(payload["total_bytes"], int) or payload["total_bytes"] < 0:
            raise MalformedMessageError("FILE_COMPLETE 'total_bytes' must be a non-negative integer.")
        if not isinstance(payload["sha256"], str) or len(payload["sha256"]) != 64:
            raise MalformedMessageError("FILE_COMPLETE 'sha256' must be a 64-char hex string.")
    elif msg_type == MessageType.VERIFY_RESULT:
        if payload["status"] not in {"SUCCESS", "FAILED"}:
            raise MalformedMessageError("VERIFY_RESULT 'status' must be 'SUCCESS' or 'FAILED'.")


def encode_frame(frame_type: FrameType, payload: bytes) -> bytes:
    """Prefix a payload with the 5-byte [length][frame_type] header."""
    if not payload:
        raise ProtocolError("Cannot encode an empty frame payload.")
    if frame_type == FrameType.CONTROL and len(payload) > MAX_HEADER_SIZE:
        raise FrameTooLargeError(f"Control frame exceeds MAX_HEADER_SIZE ({MAX_HEADER_SIZE}).")
    if frame_type == FrameType.BINARY and len(payload) > CHUNK_SIZE:
        raise FrameTooLargeError(f"Binary frame exceeds CHUNK_SIZE ({CHUNK_SIZE}).")

    header = HEADER_STRUCT.pack(len(payload), int(frame_type))
    return header + payload


def _reject_non_standard_json(constant: str) -> None:
    """Reject NaN/Infinity JSON constants that are invalid in strict JSON."""
    raise MalformedMessageError(f"Non-standard JSON constant not allowed: {constant}")


def decode_control_bytes(raw_bytes: bytes) -> ControlMessage:
    """Decode UTF-8 JSON bytes into a validated ControlMessage."""
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MalformedMessageError("Control frame payload is not valid UTF-8.") from exc

    try:
        data = json.loads(text, parse_constant=_reject_non_standard_json)
    except json.JSONDecodeError as exc:
        raise MalformedMessageError(f"Invalid JSON in control frame: {exc.msg}") from exc

    return validate_control_dict(data)


def send_control_message(
    sock: socket.socket,
    msg_type: MessageType,
    payload: dict[str, Any],
) -> ControlMessage:
    """Build, validate, frame, and transmit a JSON control message over TCP."""
    message = ControlMessage(type=msg_type, payload=payload)
    validate_control_dict(message.to_dict())
    frame_bytes = encode_frame(FrameType.CONTROL, message.to_bytes())
    send_all(sock, frame_bytes)
    return message


def send_binary_chunk(sock: socket.socket, chunk: bytes) -> None:
    """Frame and transmit a raw binary file chunk over TCP."""
    if not chunk:
        raise ProtocolError("Cannot send an empty binary chunk.")
    frame_bytes = encode_frame(FrameType.BINARY, chunk)
    send_all(sock, frame_bytes)


def receive_frame(sock: socket.socket) -> Frame:
    """Read and decode a single complete TLV frame from a TCP socket."""
    header_bytes = recv_exact(sock, HEADER_SIZE)
    payload_length, raw_type = HEADER_STRUCT.unpack(header_bytes)

    try:
        frame_type = FrameType(raw_type)
    except ValueError as exc:
        raise UnknownFrameTypeError(f"Unknown frame type byte: 0x{raw_type:02x}") from exc

    if payload_length == 0:
        raise MalformedMessageError("Received frame with zero payload length.")

    max_allowed = MAX_HEADER_SIZE if frame_type == FrameType.CONTROL else CHUNK_SIZE
    if payload_length > max_allowed:
        raise FrameTooLargeError(
            f"Incoming {frame_type.name} frame length ({payload_length}) exceeds limit ({max_allowed})."
        )

    payload = recv_exact(sock, payload_length)

    if frame_type == FrameType.CONTROL:
        return Frame(frame_type=frame_type, control=decode_control_bytes(payload))
    return Frame(frame_type=frame_type, binary_data=payload)
