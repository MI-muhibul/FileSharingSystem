"""Receive Files screen showing download folder and recently received files."""

import os
from pathlib import Path
import subprocess
import sys
import customtkinter as ctk

from config.settings import DOWNLOAD_DIR
from gui.theme import COLORS, make_font
from transfer.stats import format_bytes


class ReceiveFilesView(ctk.CTkFrame):
    """Displays the download directory and lists verified received files."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        download_dir: Path | str = DOWNLOAD_DIR,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_folder_card()
        self._build_files_card()
        self.refresh()

    def _build_folder_card(self) -> None:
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
            text="Downloads Directory",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            card,
            text=str(self.download_dir),
            font=make_font(12, mono=True),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 14))

        ctk.CTkButton(
            btn_row,
            text="Open Folder",
            height=34,
            corner_radius=8,
            fg_color=COLORS["accent_primary"],
            hover_color=COLORS["accent_hover"],
            font=make_font(12, "bold"),
            command=self._open_folder,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="Refresh List",
            height=34,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(12, "bold"),
            command=self.refresh,
        ).pack(side="left")

    def _build_files_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 20))
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Received Files",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 8))

        self._scroll = ctk.CTkScrollableFrame(card, fg_color="transparent", corner_radius=0)
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._scroll.grid_columnconfigure(0, weight=1)

    def refresh(self) -> None:
        """Scan download_dir and render verified files (excluding .part temp files)."""
        for widget in self._scroll.winfo_children():
            widget.destroy()

        files = sorted(
            [p for p in self.download_dir.iterdir() if p.is_file() and not p.name.endswith(".part")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        if not files:
            ctk.CTkLabel(
                self._scroll,
                text="No received files yet.",
                font=make_font(13),
                text_color=COLORS["text_secondary"],
            ).grid(row=0, column=0, pady=36)
            return

        for idx, path in enumerate(files):
            row = ctk.CTkFrame(
                self._scroll,
                fg_color=COLORS["bg_app"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=8,
            )
            row.grid(row=idx, column=0, sticky="ew", pady=(0, 6))
            row.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                row,
                text=path.name,
                font=make_font(13, "bold"),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=12, pady=8)

            ctk.CTkLabel(
                row,
                text=format_bytes(path.stat().st_size),
                font=make_font(12, mono=True),
                text_color=COLORS["text_secondary"],
            ).grid(row=0, column=1, sticky="e", padx=12, pady=8)

    def _open_folder(self) -> None:
        self.download_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(self.download_dir)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(self.download_dir)])
        else:
            subprocess.Popen(["xdg-open", str(self.download_dir)])
