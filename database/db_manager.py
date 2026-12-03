"""SQLite persistence for NetBridge transfer history and SHA-256 verification logs."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Any, Optional

from config.settings import DB_PATH


class DatabaseManager:
    """Thread-safe SQLite manager for recording file transfers and integrity checks."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with row dictionary access."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        """Create the transfer_integrity table if it does not already exist."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transfer_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    transfer_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    expected_sha256 TEXT NOT NULL,
                    actual_sha256 TEXT NOT NULL,
                    verification_status TEXT NOT NULL CHECK (verification_status IN ('SUCCESS', 'FAILED')),
                    transfer_status TEXT NOT NULL,
                    peer_ip TEXT,
                    error_message TEXT,
                    recorded_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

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
    ) -> None:
        """Insert a transfer integrity verification record into SQLite."""
        if verification_status not in {"SUCCESS", "FAILED"}:
            raise ValueError(f"verification_status must be 'SUCCESS' or 'FAILED', got {verification_status!r}")

        recorded_at = datetime.now(timezone.utc).isoformat()
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO transfer_history (
                    transfer_id, filename, file_size, expected_sha256, actual_sha256,
                    verification_status, transfer_status, peer_ip, error_message, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transfer_id,
                    filename,
                    file_size,
                    expected_sha256,
                    actual_sha256,
                    verification_status,
                    transfer_status,
                    peer_ip,
                    error_message,
                    recorded_at,
                ),
            )
            conn.commit()

    def get_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return the most recent transfer and verification records."""
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM transfer_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]
