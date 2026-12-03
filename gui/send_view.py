"""NetBridge Send Files screen for selecting receivers, queuing files, and starting transfers."""

from pathlib import Path
import threading
from tkinter import filedialog
from typing import Callable, Optional
import uuid
import customtkinter as ctk

from gui.active_transfers_view import ActiveTransfersView
from gui.theme import COLORS, make_font
from transfer import TransferCancelledError, TransferError
from transfer.sender import send_file_to_endpoint
from transfer.stats import TransferStats, format_bytes


class SendFilesView(ctk.CTkScrollableFrame):
    """GUI view for selecting local files and dispatching background TCP transfers."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        active_transfers_view: ActiveTransfersView,
        on_navigate_active: Optional[Callable[[], None]] = None,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._active_view = active_transfers_view
        self._on_navigate_active = on_navigate_active
        self._receivers: list[str] = []
        self._queued_files: list[Path] = []

        self.grid_columnconfigure(0, weight=1)
        self._build_receiver_card()
        self._build_file_picker_card()
        self._build_queue_card()

    def _build_receiver_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 16))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Select Connected Receiver",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 8))

        self._receiver_menu = ctk.CTkOptionMenu(
            card,
            values=["No connected receiver"],
            height=36,
            corner_radius=8,
            font=make_font(13, mono=True),
            state="disabled",
        )
        self._receiver_menu.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 16))

    def _build_file_picker_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 16))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Select Files to Send",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            card,
            text="Files are streamed in 64 KB chunks with automatic SHA-256 integrity verification.",
            font=make_font(12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 16))

        ctk.CTkButton(
            btn_row,
            text="Browse Files...",
            height=36,
            corner_radius=8,
            fg_color=COLORS["accent_primary"],
            hover_color=COLORS["accent_hover"],
            font=make_font(13, "bold"),
            command=self.browse_files,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            btn_row,
            text="Clear Queue",
            height=36,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(13, "bold"),
            command=self.clear_queue,
        ).pack(side="left")

    def _build_queue_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=2, column=0, sticky="nsew", padx=24, pady=(0, 24))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Queued Files",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 8))

        self._queue_list = ctk.CTkFrame(card, fg_color="transparent")
        self._queue_list.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))
        self._queue_list.grid_columnconfigure(0, weight=1)

        footer = ctk.CTkFrame(card, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 16))
        footer.grid_columnconfigure(0, weight=1)

        self._status_lbl = ctk.CTkLabel(
            footer,
            text="",
            font=make_font(12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self._status_lbl.grid(row=0, column=0, sticky="w")

        self._send_btn = ctk.CTkButton(
            footer,
            text="Send Files",
            height=36,
            corner_radius=8,
            fg_color=COLORS["status_success"],
            hover_color="#15803D",
            font=make_font(13, "bold"),
            state="disabled",
            command=self.send_queued_files,
        )
        self._send_btn.grid(row=0, column=1, sticky="e")

        self._render_queue()

    def set_receivers(self, endpoints: list[str]) -> None:
        """Update the receiver dropdown with currently connected server endpoints."""
        self._receivers = list(endpoints)
        if self._receivers:
            self._receiver_menu.configure(values=self._receivers, state="normal")
            self._receiver_menu.set(self._receivers[0])
        else:
            self._receiver_menu.configure(values=["No connected receiver"], state="disabled")
            self._receiver_menu.set("No connected receiver")
        self._sync_send_button()

    def add_files(self, paths: list[Path | str]) -> None:
        """Add file paths to the send queue without duplicating entries."""
        existing = {p.resolve() for p in self._queued_files}
        for raw in paths:
            path = Path(raw)
            if path.is_file() and path.resolve() not in existing:
                self._queued_files.append(path)
                existing.add(path.resolve())
        self._render_queue()
        self._sync_send_button()

    def browse_files(self) -> None:
        """Open native file dialog to select one or more files."""
        selected = filedialog.askopenfilenames(title="Select files to send")
        if selected:
            self.add_files(list(selected))

    def remove_file(self, path: Path) -> None:
        """Remove a single file from the queue."""
        self._queued_files = [p for p in self._queued_files if p != path]
        self._render_queue()
        self._sync_send_button()

    def clear_queue(self) -> None:
        """Remove all files from the send queue."""
        self._queued_files.clear()
        self._render_queue()
        self._sync_send_button()

    def send_queued_files(self) -> None:
        """Dispatch a background transfer thread for each queued file."""
        if not self._receivers or not self._queued_files:
            return

        endpoint = self._receiver_menu.get().strip()
        if ":" not in endpoint:
            self._status_lbl.configure(text="Invalid receiver endpoint.", text_color=COLORS["status_danger"])
            return

        host, port_str = endpoint.rsplit(":", 1)
        port = int(port_str)
        files_to_send = list(self._queued_files)
        self.clear_queue()

        for file_path in files_to_send:
            cancel_event = threading.Event()
            fallback_id = f"tx-{uuid.uuid4().hex[:8]}"
            registered_id: list[Optional[str]] = [None]

            def on_stats(stats: TransferStats, ce=cancel_event, rid=registered_id) -> None:
                if rid[0] is None:
                    rid[0] = stats.transfer_id
                    self._active_view.register_cancel_event(stats.transfer_id, ce)
                self._active_view.push_stats(stats)

            def worker(fp=file_path, ce=cancel_event, cb=on_stats, fid=fallback_id, rid=registered_id) -> None:
                try:
                    send_file_to_endpoint(host, port, fp, on_stats=cb, cancel_event=ce)
                except TransferCancelledError:
                    pass
                except (TransferError, OSError) as exc:
                    self._active_view.push_failure(rid[0] or fid, fp.name, str(exc))

            threading.Thread(
                target=worker,
                name=f"GuiSendWorker-{file_path.name}",
                daemon=True,
            ).start()

        self._status_lbl.configure(
            text=f"Started {len(files_to_send)} transfer(s) to {endpoint}.",
            text_color=COLORS["status_success"],
        )
        if self._on_navigate_active is not None:
            self._on_navigate_active()

    def _render_queue(self) -> None:
        for widget in self._queue_list.winfo_children():
            widget.destroy()

        if not self._queued_files:
            ctk.CTkLabel(
                self._queue_list,
                text="No files selected. Click 'Browse Files...' to add files.",
                font=make_font(12),
                text_color=COLORS["text_secondary"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", pady=8)
            return

        for idx, path in enumerate(self._queued_files):
            row = ctk.CTkFrame(
                self._queue_list,
                fg_color=COLORS["bg_app"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=8,
            )
            row.grid(row=idx, column=0, sticky="ew", pady=(0, 6))
            row.grid_columnconfigure(0, weight=1)

            size_text = format_bytes(path.stat().st_size)
            ctk.CTkLabel(
                row,
                text=f"{path.name}   ({size_text})",
                font=make_font(13, "bold"),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=12, pady=8)

            ctk.CTkButton(
                row,
                text="Remove",
                width=72,
                height=26,
                corner_radius=6,
                fg_color=COLORS["bg_subtle"],
                hover_color=COLORS["border"],
                text_color=COLORS["text_primary"],
                font=make_font(11, "bold"),
                command=lambda p=path: self.remove_file(p),
            ).grid(row=0, column=1, sticky="e", padx=10, pady=6)

    def _sync_send_button(self) -> None:
        ready = bool(self._receivers) and bool(self._queued_files)
        self._send_btn.configure(state="normal" if ready else "disabled")
