"""Settings screen for NetBridge appearance and configuration inspection."""

from pathlib import Path
from typing import Callable
import customtkinter as ctk

from config.settings import CHUNK_SIZE, CLIENT_TIMEOUT, DEFAULT_PORT, DOWNLOAD_DIR, MAX_CLIENTS, MAX_FILE_SIZE
from gui.theme import COLORS, make_font
from transfer.stats import format_bytes


class SettingsView(ctk.CTkScrollableFrame):
    """Displays NetBridge runtime configuration and appearance controls."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_theme_change: Callable[[str], None],
        port: int = DEFAULT_PORT,
        download_dir: Path | str = DOWNLOAD_DIR,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._on_theme_change = on_theme_change
        self._port = port
        self._download_dir = Path(download_dir)
        self.grid_columnconfigure(0, weight=1)

        self._build_appearance_card()
        self._build_network_card()

    def _build_appearance_card(self) -> None:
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
            text="Appearance",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 8))

        self._theme_seg = ctk.CTkSegmentedButton(
            card,
            values=["System", "Dark", "Light"],
            command=self._on_theme_change,
            font=make_font(12, "bold"),
            height=34,
        )
        self._theme_seg.set("Dark")
        self._theme_seg.grid(row=1, column=0, sticky="w", padx=16, pady=(0, 16))

    def set_theme(self, mode: str) -> None:
        """Synchronize the Settings theme segmented button."""
        self._theme_seg.set(mode)

    def _build_network_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 24))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Active Configuration (config/settings.py)",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 10))

        items = [
            ("Default TCP Port", str(self._port)),
            ("Max Connected Clients", str(MAX_CLIENTS)),
            ("Idle Client Timeout", f"{CLIENT_TIMEOUT:.1f}s"),
            ("Transfer Chunk Size", format_bytes(CHUNK_SIZE)),
            ("Max File Size Limit", format_bytes(MAX_FILE_SIZE)),
            ("Download Directory", str(self._download_dir)),
        ]
        for idx, (label, val) in enumerate(items, start=1):
            ctk.CTkLabel(
                card,
                text=label,
                font=make_font(13, "bold"),
                text_color=COLORS["text_secondary"],
                anchor="w",
            ).grid(row=idx, column=0, sticky="w", padx=16, pady=6)

            ctk.CTkLabel(
                card,
                text=val,
                font=make_font(13, mono=True),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).grid(row=idx, column=1, sticky="w", padx=16, pady=6)

        ctk.CTkLabel(card, text="", height=8).grid(row=len(items) + 1, column=0)
