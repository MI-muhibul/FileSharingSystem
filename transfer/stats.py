"""Real-time, GUI-independent file transfer statistics for NetBridge."""

from dataclasses import dataclass
import time
from typing import Any, Callable, Optional

from transfer import TransferStatus


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string (B, KB, MB, GB)."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def format_duration(seconds: Optional[float]) -> str:
    """Format seconds into MM:SS or HH:MM:SS, returning '--:--' when unknown."""
    if seconds is None or seconds < 0:
        return "--:--"
    total_secs = int(round(seconds))
    hours, remainder = divmod(total_secs, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass(frozen=True)
class TransferStats:
    """Immutable snapshot of a single transfer's real-time metrics for GUI or CLI."""

    transfer_id: str
    filename: str
    total_bytes: int
    transferred_bytes: int
    percentage: float
    current_speed_bps: float
    average_speed_bps: float
    elapsed_seconds: float
    eta_seconds: Optional[float]
    status: TransferStatus

    def to_dict(self) -> dict[str, Any]:
        """Serialize statistics into a plain dictionary for GUI or JSON consumers."""
        return {
            "transfer_id": self.transfer_id,
            "filename": self.filename,
            "total_bytes": self.total_bytes,
            "transferred_bytes": self.transferred_bytes,
            "percentage": round(self.percentage, 2),
            "current_speed_bps": round(self.current_speed_bps, 2),
            "average_speed_bps": round(self.average_speed_bps, 2),
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "eta_seconds": round(self.eta_seconds, 2) if self.eta_seconds is not None else None,
            "status": self.status.value,
        }

    def format_summary(self) -> str:
        """Return a concise single-line human-readable status summary."""
        cur_speed = f"{format_bytes(int(self.current_speed_bps))}/s"
        avg_speed = f"{format_bytes(int(self.average_speed_bps))}/s"
        eta_str = format_duration(self.eta_seconds)
        return (
            f"[{self.transfer_id}] {self.filename} | "
            f"{format_bytes(self.transferred_bytes)} / {format_bytes(self.total_bytes)} "
            f"({self.percentage:.1f}%) | Cur: {cur_speed} | Avg: {avg_speed} | "
            f"ETA: {eta_str} | Status: {self.status.value}"
        )


class TransferStatsTracker:
    """Independent per-transfer monotonic clock tracker for speed, progress, and ETA."""

    def __init__(
        self,
        transfer_id: str,
        filename: str,
        total_bytes: int,
        clock: Callable[[], float] = time.monotonic,
        speed_window_seconds: float = 0.5,
    ) -> None:
        if total_bytes < 0:
            raise ValueError(f"total_bytes must be non-negative, got {total_bytes}")

        self.transfer_id = transfer_id
        self.filename = filename
        self.total_bytes = total_bytes
        self._clock = clock
        self._speed_window_seconds = speed_window_seconds

        now = self._clock()
        self._start_time = now
        self._last_sample_time = now
        self._last_sample_bytes = 0
        self._transferred_bytes = 0
        self._current_speed_bps = 0.0
        self._status = TransferStatus.IN_PROGRESS

    def update(self, transferred_bytes: int, status: TransferStatus = TransferStatus.IN_PROGRESS) -> TransferStats:
        """Record transferred byte count and return an updated TransferStats snapshot."""
        now = self._clock()
        clamped_bytes = max(0, min(transferred_bytes, self.total_bytes)) if self.total_bytes > 0 else 0
        self._transferred_bytes = clamped_bytes
        self._status = status

        window_dt = now - self._last_sample_time
        is_terminal = status in {TransferStatus.COMPLETED, TransferStatus.CANCELLED, TransferStatus.FAILED}

        if window_dt >= self._speed_window_seconds or (is_terminal and window_dt > 0):
            delta_bytes = clamped_bytes - self._last_sample_bytes
            self._current_speed_bps = max(0.0, delta_bytes / window_dt)
            self._last_sample_time = now
            self._last_sample_bytes = clamped_bytes
        elif self._current_speed_bps == 0.0 and (now - self._start_time) > 0 and clamped_bytes > 0:
            # Provide an initial instantaneous speed estimate before the first window elapses
            self._current_speed_bps = clamped_bytes / (now - self._start_time)

        return self.snapshot(now=now)

    def finish(self, status: TransferStatus) -> TransferStats:
        """Finalize the tracker with a terminal status (COMPLETED, CANCELLED, FAILED)."""
        final_bytes = self.total_bytes if status == TransferStatus.COMPLETED else self._transferred_bytes
        return self.update(final_bytes, status=status)

    def snapshot(self, now: Optional[float] = None) -> TransferStats:
        """Compute and return the current TransferStats snapshot."""
        current_time = self._clock() if now is None else now
        elapsed = max(0.0, current_time - self._start_time)

        if self.total_bytes == 0:
            percentage = 100.0 if self._status == TransferStatus.COMPLETED else 0.0
            avg_speed = 0.0
            eta_seconds: Optional[float] = 0.0
        else:
            percentage = (self._transferred_bytes / self.total_bytes) * 100.0
            avg_speed = (self._transferred_bytes / elapsed) if elapsed > 0 else 0.0

            remaining_bytes = max(0, self.total_bytes - self._transferred_bytes)
            if remaining_bytes == 0 or self._status == TransferStatus.COMPLETED:
                eta_seconds = 0.0
            else:
                effective_speed = self._current_speed_bps if self._current_speed_bps > 0 else avg_speed
                eta_seconds = (remaining_bytes / effective_speed) if effective_speed > 0 else None

        return TransferStats(
            transfer_id=self.transfer_id,
            filename=self.filename,
            total_bytes=self.total_bytes,
            transferred_bytes=self._transferred_bytes,
            percentage=percentage,
            current_speed_bps=self._current_speed_bps,
            average_speed_bps=avg_speed,
            elapsed_seconds=elapsed,
            eta_seconds=eta_seconds,
            status=self._status,
        )
