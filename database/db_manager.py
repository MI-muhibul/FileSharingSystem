"""SQLite persistence for NetBridge transfer history, metadata, devices, and SHA-256 checks."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Any, Optional

from config.settings import CHUNK_SIZE, DB_PATH
from utils.logger import get_logger


class DatabaseError(Exception):
    """Raised when a SQLite database initialization, write, or query operation fails."""


class DatabaseManager:
    """Thread-safe SQLite manager with parameterized queries and normalized tables."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self.logger = get_logger("netbridge.database")
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with foreign keys enabled and dict-like rows."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        """Initialize tables for devices, transfer history, metadata, and integrity checks."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, closing(self._connect()) as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS connected_devices (
                        device_id TEXT PRIMARY KEY,
                        device_name TEXT,
                        ip_address TEXT NOT NULL,
                        port INTEGER,
                        first_seen_at TEXT NOT NULL,
                        last_seen_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS transfer_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        transfer_id TEXT UNIQUE NOT NULL,
                        filename TEXT NOT NULL,
                        file_size INTEGER NOT NULL,
                        sender TEXT NOT NULL,
                        receiver TEXT NOT NULL,
                        transfer_time REAL NOT NULL DEFAULT 0.0,
                        transfer_status TEXT NOT NULL,
                        started_at TEXT NOT NULL,
                        completed_at TEXT
                    );

                    CREATE TABLE IF NOT EXISTS transfer_metadata (
                        transfer_id TEXT PRIMARY KEY
                            REFERENCES transfer_history(transfer_id) ON DELETE CASCADE,
                        chunk_size INTEGER NOT NULL,
                        total_chunks INTEGER NOT NULL,
                        filepath TEXT,
                        direction TEXT NOT NULL DEFAULT 'DOWNLOAD',
                        error_message TEXT
                    );

                    CREATE TABLE IF NOT EXISTS integrity_verifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        transfer_id TEXT NOT NULL
                            REFERENCES transfer_history(transfer_id) ON DELETE CASCADE,
                        expected_sha256 TEXT NOT NULL,
                        actual_sha256 TEXT NOT NULL,
                        verification_result TEXT NOT NULL
                            CHECK (verification_result IN ('SUCCESS', 'FAILED')),
                        verified_at TEXT NOT NULL
                    );
                    """
                )
                conn.commit()
        except sqlite3.Error as exc:
            self.logger.error("Failed to initialize SQLite schema at %s: %s", self.db_path, exc)
            raise DatabaseError(f"Database initialization failed: {exc}") from exc

    def upsert_device(
        self,
        device_id: str,
        ip_address: str,
        port: Optional[int] = None,
        device_name: Optional[str] = None,
    ) -> None:
        """Insert or update a connected peer device record."""
        now = datetime.now(timezone.utc).isoformat()
        try:
            with self._lock, closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO connected_devices (
                        device_id, device_name, ip_address, port, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(device_id) DO UPDATE SET
                        device_name = COALESCE(excluded.device_name, connected_devices.device_name),
                        ip_address = excluded.ip_address,
                        port = COALESCE(excluded.port, connected_devices.port),
                        last_seen_at = excluded.last_seen_at
                    """,
                    (device_id, device_name, ip_address, port, now, now),
                )
                conn.commit()
        except sqlite3.Error as exc:
            self.logger.error("Failed to upsert device %s: %s", device_id, exc)
            raise DatabaseError(f"Failed to store device record: {exc}") from exc

    def get_devices(self, limit: int = 50) -> list[dict[str, Any]]:
        """Retrieve recently seen connected devices ordered by last_seen_at."""
        try:
            with self._lock, closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT * FROM connected_devices ORDER BY last_seen_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            self.logger.error("Failed to query devices: %s", exc)
            raise DatabaseError(f"Failed to retrieve devices: {exc}") from exc

    def record_transfer(
        self,
        transfer_id: str,
        filename: str,
        file_size: int,
        sender: str,
        receiver: str,
        transfer_time: float,
        transfer_status: str,
        expected_sha256: str,
        actual_sha256: str,
        verification_result: str,
        chunk_size: int = CHUNK_SIZE,
        filepath: Optional[str] = None,
        direction: str = "DOWNLOAD",
        error_message: Optional[str] = None,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
    ) -> None:
        """Atomically record transfer history, metadata, and SHA-256 verification status."""
        if verification_result not in {"SUCCESS", "FAILED"}:
            raise ValueError(f"verification_result must be 'SUCCESS' or 'FAILED', got {verification_result!r}")

        now = datetime.now(timezone.utc).isoformat()
        start_ts = started_at or now
        end_ts = completed_at or now
        total_chunks = (file_size + chunk_size - 1) // chunk_size if file_size > 0 and chunk_size > 0 else 0

        try:
            with self._lock, closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO transfer_history (
                        transfer_id, filename, file_size, sender, receiver,
                        transfer_time, transfer_status, started_at, completed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(transfer_id) DO UPDATE SET
                        transfer_time = excluded.transfer_time,
                        transfer_status = excluded.transfer_status,
                        completed_at = excluded.completed_at
                    """,
                    (
                        transfer_id,
                        filename,
                        file_size,
                        sender,
                        receiver,
                        float(transfer_time),
                        transfer_status,
                        start_ts,
                        end_ts,
                    ),
                )

                conn.execute(
                    """
                    INSERT INTO transfer_metadata (
                        transfer_id, chunk_size, total_chunks, filepath, direction, error_message
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(transfer_id) DO UPDATE SET
                        filepath = COALESCE(excluded.filepath, transfer_metadata.filepath),
                        error_message = excluded.error_message
                    """,
                    (transfer_id, chunk_size, total_chunks, filepath, direction, error_message),
                )

                conn.execute(
                    """
                    INSERT INTO integrity_verifications (
                        transfer_id, expected_sha256, actual_sha256, verification_result, verified_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (transfer_id, expected_sha256, actual_sha256, verification_result, end_ts),
                )
                conn.commit()
        except sqlite3.Error as exc:
            self.logger.error("Failed to record transfer %s: %s", transfer_id, exc)
            raise DatabaseError(f"Failed to record transfer: {exc}") from exc

    def record_verification(
        self,
        transfer_id: str,
        filename: str,
        file_size: int,
        expected_sha256: str,
        actual_sha256: str,
        verification_status: str,
        transfer_status: str,
        peer_ip: Optional[str] = None,
        error_message: Optional[str] = None,
        transfer_time: float = 0.0,
    ) -> None:
        """Compatibility helper used by FileReceiver to persist transfer and integrity checks."""
        self.record_transfer(
            transfer_id=transfer_id,
            filename=filename,
            file_size=file_size,
            sender=peer_ip or "unknown",
            receiver="local",
            transfer_time=transfer_time,
            transfer_status=transfer_status,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            verification_result=verification_status,
            error_message=error_message,
        )

    def get_history(
        self,
        limit: int = 50,
        verification_result: Optional[str] = None,
        search_query: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Retrieve joined transfer history, metadata, and latest verification results."""
        sql = """
            SELECT
                h.id,
                h.transfer_id,
                h.filename,
                h.file_size,
                h.sender,
                h.receiver,
                h.transfer_time,
                h.transfer_status,
                h.started_at,
                h.completed_at,
                m.chunk_size,
                m.total_chunks,
                m.filepath,
                m.direction,
                m.error_message,
                v.expected_sha256,
                v.actual_sha256,
                v.verification_result,
                v.verification_result AS verification_status,
                v.verified_at
            FROM transfer_history h
            LEFT JOIN transfer_metadata m ON h.transfer_id = m.transfer_id
            LEFT JOIN integrity_verifications v ON v.id = (
                SELECT iv.id FROM integrity_verifications iv
                WHERE iv.transfer_id = h.transfer_id
                ORDER BY iv.id DESC LIMIT 1
            )
            WHERE 1 = 1
        """
        params: list[Any] = []

        if verification_result in {"SUCCESS", "FAILED"}:
            sql += " AND v.verification_result = ?"
            params.append(verification_result)

        if search_query and search_query.strip():
            like_term = f"%{search_query.strip()}%"
            sql += " AND (h.filename LIKE ? OR h.sender LIKE ? OR h.receiver LIKE ?)"
            params.extend([like_term, like_term, like_term])

        sql += " ORDER BY h.id DESC LIMIT ?"
        params.append(limit)

        try:
            with self._lock, closing(self._connect()) as conn:
                rows = conn.execute(sql, params).fetchall()
                return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            self.logger.error("Failed to query transfer history: %s", exc)
            raise DatabaseError(f"Failed to retrieve transfer history: {exc}") from exc

    def get_transfer_by_id(self, transfer_id: str) -> Optional[dict[str, Any]]:
        """Retrieve full details for a single transfer_id."""
        try:
            with self._lock, closing(self._connect()) as conn:
                row = conn.execute(
                    """
                    SELECT
                        h.*, m.chunk_size, m.total_chunks, m.filepath, m.direction, m.error_message,
                        v.expected_sha256, v.actual_sha256, v.verification_result, v.verified_at
                    FROM transfer_history h
                    LEFT JOIN transfer_metadata m ON h.transfer_id = m.transfer_id
                    LEFT JOIN integrity_verifications v ON v.transfer_id = h.transfer_id
                    WHERE h.transfer_id = ?
                    ORDER BY v.id DESC LIMIT 1
                    """,
                    (transfer_id,),
                ).fetchone()
                return dict(row) if row is not None else None
        except sqlite3.Error as exc:
            self.logger.error("Failed to fetch transfer %s: %s", transfer_id, exc)
            raise DatabaseError(f"Failed to fetch transfer {transfer_id}: {exc}") from exc

    def clear_history(self) -> None:
        """Delete all transfer history, metadata, and verification records."""
        try:
            with self._lock, closing(self._connect()) as conn:
                conn.execute("DELETE FROM transfer_history")
                conn.commit()
        except sqlite3.Error as exc:
            self.logger.error("Failed to clear transfer history: %s", exc)
            raise DatabaseError(f"Failed to clear history: {exc}") from exc
