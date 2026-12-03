"""Real-time Active Transfers screen with progress bars, speed, ETA, and cancellation."""

import queue
import threading
from typing import Any, Callable, Optional
import customtkinter as ctk

from gui.theme import COLORS, make_font
from transfer import TransferStatus
from transfer.stats import TransferStats, format_bytes, format_duration


class TransferCard(ctk.CTkFrame):
    """Individual transfer card displaying progress bar, speed, ETA, status, and cancel button."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        transfer_id: str,
        filename: str,
        on_cancel: Callable[[str], None],
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
            **kwargs,
        )
        self.transfer_id = transfer_id
        self._on_cancel = on_cancel
        self.grid_columnconfigure(0, weight=1)

        # Row 0: Filename + Status badge
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        top.grid_columnconfigure(0, weight=1)

        self._name_lbl = ctk.CTkLabel(
            top,
            text=f"{filename}   [{transfer_id}]",
            font=make_font(14, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        )
        self._name_lbl.grid(row=0, column=0, sticky="w")

        self._status_lbl = ctk.CTkLabel(
            top,
            text="IN_PROGRESS",
            font=make_font(12, "bold"),
            text_color=COLORS["accent_primary"],
            anchor="e",
        )
        self._status_lbl.grid(row=0, column=1, sticky="e")

        # Row 1: Progress bar + percentage
        prog_row = ctk.CTkFrame(self, fg_color="transparent")
        prog_row.grid(row=1, column=0, sticky="ew", padx=16, pady=4)
        prog_row.grid_columnconfigure(0, weight=1)

        self._progress_bar = ctk.CTkProgressBar(
            prog_row,
            height=10,
            corner_radius=5,
            progress_color=COLORS["accent_primary"],
            fg_color=COLORS["bg_subtle"],
        )
        self._progress_bar.set(0.0)
        self._progress_bar.grid(row=0, column=0, sticky="ew", padx=(0, 12))

        self._pct_lbl = ctk.CTkLabel(
            prog_row,
            text="0.0%",
            width=56,
            font=make_font(12, "bold", mono=True),
            text_color=COLORS["text_primary"],
            anchor="e",
        )
        self._pct_lbl.grid(row=0, column=1, sticky="e")

        # Row 2: Metrics strip + Cancel button
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 12))
        bottom.grid_columnconfigure(0, weight=1)

        self._metrics_lbl = ctk.CTkLabel(
            bottom,
            text="0 B / 0 B  •  Speed: 0 B/s  •  Avg: 0 B/s  •  ETA: --:--",
            font=make_font(12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self._metrics_lbl.grid(row=0, column=0, sticky="w")

        self._cancel_btn = ctk.CTkButton(
            bottom,
            text="Cancel",
            width=84,
            height=28,
            corner_radius=6,
            fg_color=COLORS["status_danger"],
            hover_color="#B91C1C",
            font=make_font(12, "bold"),
            command=lambda: self._on_cancel(self.transfer_id),
        )
        self._cancel_btn.grid(row=0, column=1, sticky="e")

    def update_from_stats(self, stats: TransferStats, error_msg: Optional[str] = None) -> None:
        """Update all widgets on this card from a TransferStats snapshot."""
        self._progress_bar.set(max(0.0, min(1.0, stats.percentage / 100.0)))
        self._pct_lbl.configure(text=f"{stats.percentage:.1f}%")

        cur_speed = f"{format_bytes(int(stats.current_speed_bps))}/s"
        avg_speed = f"{format_bytes(int(stats.average_speed_bps))}/s"
        eta_text = format_duration(stats.eta_seconds)
        size_text = f"{format_bytes(stats.transferred_bytes)} / {format_bytes(stats.total_bytes)}"

        if error_msg:
            self._metrics_lbl.configure(text=f"{size_text}  •  {error_msg}")
        else:
            self._metrics_lbl.configure(
                text=f"{size_text}  •  Speed: {cur_speed}  •  Avg: {avg_speed}  •  ETA: {eta_text}"
            )

        status = stats.status
        if status == TransferStatus.COMPLETED:
            self._status_lbl.configure(text="COMPLETED ✓", text_color=COLORS["status_success"])
            self._progress_bar.configure(progress_color=COLORS["status_success"])
            self._cancel_btn.configure(state="disabled", text="Done", fg_color=COLORS["bg_subtle"])
        elif status == TransferStatus.CANCELLED:
            self._status_lbl.configure(text="CANCELLED", text_color=COLORS["status_warning"])
            self._progress_bar.configure(progress_color=COLORS["status_warning"])
            self._cancel_btn.configure(state="disabled", text="Cancelled", fg_color=COLORS["bg_subtle"])
        elif status == TransferStatus.FAILED:
            self._status_lbl.configure(text="FAILED", text_color=COLORS["status_danger"])
            self._progress_bar.configure(progress_color=COLORS["status_danger"])
            self._cancel_btn.configure(state="disabled", text="Failed", fg_color=COLORS["bg_subtle"])
        else:
            self._status_lbl.configure(text=status.value, text_color=COLORS["accent_primary"])


class ActiveTransfersView(ctk.CTkFrame):
    """Thread-safe Active Transfers screen polling TransferStats updates via after()."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_active_count_change: Optional[Callable[[int], None]] = None,
        on_cancel_fallback: Optional[Callable[[str], bool]] = None,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._on_active_count_change = on_active_count_change
        self._on_cancel_fallback = on_cancel_fallback
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cards: dict[str, TransferCard] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_ids: set[str] = set()

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()
        self._build_list()
        self.after(50, self._poll_ui_queue)

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        header.grid_columnconfigure(0, weight=1)

        self._summary_lbl = ctk.CTkLabel(
            header,
            text="No active transfers",
            font=make_font(13, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self._summary_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            header,
            text="Clear Finished",
            width=116,
            height=30,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(12, "bold"),
            command=self._clear_finished,
        ).grid(row=0, column=1, sticky="e")

    def _build_list(self) -> None:
        self._scroll = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0)
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 20))
        self._scroll.grid_columnconfigure(0, weight=1)

        self._empty_lbl = ctk.CTkLabel(
            self._scroll,
            text="No transfers yet. Go to 'Send Files' to start a file transfer.",
            font=make_font(13),
            text_color=COLORS["text_secondary"],
        )
        self._empty_lbl.grid(row=0, column=0, pady=40)

    def register_cancel_event(self, transfer_id: str, cancel_event: threading.Event) -> None:
        """Associate a threading.Event with a transfer_id so the Cancel button can abort it."""
        self._cancel_events[transfer_id] = cancel_event

    def push_stats(self, stats: TransferStats) -> None:
        """Thread-safe method called from background transfer workers."""
        self._ui_queue.put(("stats", stats))

    def push_failure(self, transfer_id: str, filename: str, message: str) -> None:
        """Thread-safe method to report an error before or during a transfer."""
        self._ui_queue.put(("failure", (transfer_id, filename, message)))

    def _cancel_transfer(self, transfer_id: str) -> None:
        ev = self._cancel_events.get(transfer_id)
        if ev is not None:
            ev.set()
        elif self._on_cancel_fallback is not None:
            self._on_cancel_fallback(transfer_id)

    def _poll_ui_queue(self) -> None:
        """Drain queued events, coalescing multiple stats updates per transfer_id per tick."""
        latest_stats: dict[str, TransferStats] = {}
        failures: list[tuple[str, str, str]] = []
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "stats":
                    latest_stats[payload.transfer_id] = payload
                elif kind == "failure":
                    failures.append(payload)
        except queue.Empty:
            pass

        for stats in latest_stats.values():
            self._apply_stats(stats)
        for tid, fname, msg in failures:
            self._apply_failure(tid, fname, msg)

        self.after(50, self._poll_ui_queue)

    def _apply_stats(self, stats: TransferStats) -> None:
        if self._empty_lbl.winfo_exists():
            self._empty_lbl.grid_forget()

        card = self._cards.get(stats.transfer_id)
        if card is None:
            card = TransferCard(
                self._scroll,
                transfer_id=stats.transfer_id,
                filename=stats.filename,
                on_cancel=self._cancel_transfer,
            )
            row_idx = len(self._cards)
            card.grid(row=row_idx, column=0, sticky="ew", pady=(0, 10))
            self._cards[stats.transfer_id] = card

        card.update_from_stats(stats)

        if stats.status in {TransferStatus.PENDING, TransferStatus.IN_PROGRESS}:
            self._active_ids.add(stats.transfer_id)
        else:
            self._active_ids.discard(stats.transfer_id)
        self._sync_counts()

    def _apply_failure(self, transfer_id: str, filename: str, message: str) -> None:
        if self._empty_lbl.winfo_exists():
            self._empty_lbl.grid_forget()

        card = self._cards.get(transfer_id)
        if card is None:
            card = TransferCard(
                self._scroll,
                transfer_id=transfer_id,
                filename=filename,
                on_cancel=self._cancel_transfer,
            )
            card.grid(row=len(self._cards), column=0, sticky="ew", pady=(0, 10))
            self._cards[transfer_id] = card

        failed_stats = TransferStats(
            transfer_id=transfer_id,
            filename=filename,
            total_bytes=0,
            transferred_bytes=0,
            percentage=0.0,
            current_speed_bps=0.0,
            average_speed_bps=0.0,
            elapsed_seconds=0.0,
            eta_seconds=None,
            status=TransferStatus.FAILED,
        )
        card.update_from_stats(failed_stats, error_msg=message)
        self._active_ids.discard(transfer_id)
        self._sync_counts()

    def _clear_finished(self) -> None:
        finished = [tid for tid in self._cards if tid not in self._active_ids]
        for tid in finished:
            card = self._cards.pop(tid)
            card.destroy()
            self._cancel_events.pop(tid, None)
        if not self._cards:
            self._empty_lbl.grid(row=0, column=0, pady=40)
        self._sync_counts()

    def _sync_counts(self) -> None:
        active_count = len(self._active_ids)
        self._summary_lbl.configure(
            text=f"{active_count} active transfer(s)" if active_count else "No active transfers"
        )
        if self._on_active_count_change is not None:
            self._on_active_count_change(active_count)
