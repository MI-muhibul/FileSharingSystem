"""Transfer History screen backed by SQLite DatabaseManager."""

from typing import Any
import customtkinter as ctk

from database.db_manager import DatabaseError, DatabaseManager
from gui.theme import COLORS, make_font
from gui.widgets import HistoryRow
from transfer.stats import format_bytes


class TransferHistoryView(ctk.CTkFrame):
    """Displays searchable, filterable transfer and SHA-256 verification history."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        db_manager: DatabaseManager,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._db = db_manager

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_toolbar()
        self._build_list()
        self.refresh()

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        bar.grid_columnconfigure(0, weight=1)

        self._search_entry = ctk.CTkEntry(
            bar,
            placeholder_text="Search filename or IP...",
            height=34,
            corner_radius=8,
            font=make_font(13),
        )
        self._search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self._search_entry.bind("<Return>", lambda _e: self.refresh())

        self._filter_menu = ctk.CTkOptionMenu(
            bar,
            values=["All", "SUCCESS", "FAILED"],
            width=120,
            height=34,
            corner_radius=8,
            font=make_font(12, "bold"),
            command=lambda _v: self.refresh(),
        )
        self._filter_menu.set("All")
        self._filter_menu.grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(
            bar,
            text="Refresh",
            width=84,
            height=34,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(12, "bold"),
            command=self.refresh,
        ).grid(row=0, column=2, padx=(0, 8))

        ctk.CTkButton(
            bar,
            text="Clear",
            width=72,
            height=34,
            corner_radius=8,
            fg_color=COLORS["status_danger"],
            hover_color="#B91C1C",
            font=make_font(12, "bold"),
            command=self._clear_all,
        ).grid(row=0, column=3)

    def _build_list(self) -> None:
        self._scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 20))
        self._scroll.grid_columnconfigure(0, weight=1)

    def refresh(self) -> None:
        """Reload transfer history records from SQLite using active search/filter."""
        selected = self._filter_menu.get()
        ver_filter = selected if selected in {"SUCCESS", "FAILED"} else None
        query = self._search_entry.get().strip() or None

        try:
            records: list[dict[str, Any]] = self._db.get_history(
                limit=100,
                verification_result=ver_filter,
                search_query=query,
            )
        except DatabaseError as exc:
            self._render_message(f"Database error: {exc}")
            return

        for widget in self._scroll.winfo_children():
            widget.destroy()

        if not records:
            self._render_message("No transfer records found.")
            return

        for idx, rec in enumerate(records):
            size_text = format_bytes(int(rec["file_size"]))
            peer = rec.get("sender") if rec.get("direction") == "DOWNLOAD" else rec.get("receiver")
            ts = str(rec.get("completed_at") or rec.get("started_at") or "")[:19].replace("T", " ")
            integrity = str(rec.get("verification_result") or "FAILED")

            row = HistoryRow(
                self._scroll,
                filename=str(rec["filename"]),
                size_text=size_text,
                peer_ip=str(peer or "unknown"),
                integrity=integrity,
                timestamp=ts,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=12, pady=4)

    def _clear_all(self) -> None:
        try:
            self._db.clear_history()
            self.refresh()
        except DatabaseError as exc:
            self._render_message(f"Failed to clear history: {exc}")

    def _render_message(self, text: str) -> None:
        for widget in self._scroll.winfo_children():
            widget.destroy()
        ctk.CTkLabel(
            self._scroll,
            text=text,
            font=make_font(13),
            text_color=COLORS["text_secondary"],
        ).grid(row=0, column=0, pady=36)
