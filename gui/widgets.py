"""Reusable minimalistic CustomTkinter card and status components."""

from typing import Callable, Optional
import customtkinter as ctk

from gui.theme import COLORS, make_font


class StatusPill(ctk.CTkFrame):
    """Compact colored dot + status label pill."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        text: str = "Offline",
        tone: str = "warning",
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=COLORS["bg_subtle"],
            corner_radius=12,
            height=28,
            **kwargs,
        )
        self.grid_propagate(True)

        self._dot = ctk.CTkLabel(
            self,
            text="●",
            font=make_font(11, "bold"),
            text_color=self._tone_color(tone),
            width=12,
        )
        self._dot.pack(side="left", padx=(10, 4), pady=2)

        self._label = ctk.CTkLabel(
            self,
            text=text,
            font=make_font(12, "bold"),
            text_color=COLORS["text_primary"],
        )
        self._label.pack(side="left", padx=(0, 10), pady=2)

    def set_status(self, text: str, tone: str = "success") -> None:
        """Update pill text and indicator color."""
        self._dot.configure(text_color=self._tone_color(tone))
        self._label.configure(text=text)

    @staticmethod
    def _tone_color(tone: str) -> tuple[str, str]:
        mapping = {
            "success": COLORS["status_success"],
            "warning": COLORS["status_warning"],
            "danger": COLORS["status_danger"],
            "info": COLORS["accent_primary"],
        }
        return mapping.get(tone, COLORS["text_secondary"])


class StatCard(ctk.CTkFrame):
    """Minimalistic KPI summary card with title, primary value, subtitle, and optional action."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        title: str,
        value: str,
        subtitle: str = "",
        action_text: Optional[str] = None,
        on_action: Optional[Callable[[], None]] = None,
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
        self.grid_columnconfigure(0, weight=1)

        self._title_lbl = ctk.CTkLabel(
            self,
            text=title,
            font=make_font(12, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self._title_lbl.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))

        self._value_lbl = ctk.CTkLabel(
            self,
            text=value,
            font=make_font(20, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        )
        self._value_lbl.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 4))

        self._sub_lbl = ctk.CTkLabel(
            self,
            text=subtitle,
            font=make_font(12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self._sub_lbl.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 12))

        self._action_btn: Optional[ctk.CTkButton] = None
        if action_text and on_action is not None:
            self._action_btn = ctk.CTkButton(
                self,
                text=action_text,
                command=on_action,
                height=32,
                corner_radius=8,
                fg_color=COLORS["bg_subtle"],
                hover_color=COLORS["border"],
                text_color=COLORS["text_primary"],
                font=make_font(12, "bold"),
            )
            self._action_btn.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))

    def update_values(
        self,
        value: str,
        subtitle: Optional[str] = None,
        action_text: Optional[str] = None,
    ) -> None:
        """Update displayed KPI value, subtitle, or button text."""
        self._value_lbl.configure(text=value)
        if subtitle is not None:
            self._sub_lbl.configure(text=subtitle)
        if action_text is not None and self._action_btn is not None:
            self._action_btn.configure(text=action_text)


class TransferProgressRow(ctk.CTkFrame):
    """Compact row displaying a single active transfer's progress, speed, and ETA."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        filename: str,
        direction: str,
        progress: float,
        transferred_text: str,
        speed_text: str,
        eta_text: str,
        status: str,
    ) -> None:
        super().__init__(
            master,
            fg_color=COLORS["bg_app"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=10,
        )
        self.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        top.grid_columnconfigure(0, weight=1)

        icon = "↑" if direction == "UPLOAD" else "↓"
        ctk.CTkLabel(
            top,
            text=f"{icon}  {filename}",
            font=make_font(13, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            top,
            text=f"{progress * 100:.1f}%  •  {status}",
            font=make_font(12, "bold"),
            text_color=COLORS["accent_primary"],
            anchor="e",
        ).grid(row=0, column=1, sticky="e")

        bar = ctk.CTkProgressBar(
            self,
            height=8,
            corner_radius=4,
            progress_color=COLORS["accent_primary"],
            fg_color=COLORS["bg_subtle"],
        )
        bar.set(max(0.0, min(1.0, progress)))
        bar.grid(row=1, column=0, sticky="ew", padx=12, pady=4)

        ctk.CTkLabel(
            self,
            text=f"{transferred_text}   |   {speed_text}   |   ETA: {eta_text}",
            font=make_font(11),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=2, column=0, sticky="ew", padx=12, pady=(2, 10))


class HistoryRow(ctk.CTkFrame):
    """Compact row displaying a completed/failed transfer and SHA-256 verification status."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        filename: str,
        size_text: str,
        peer_ip: str,
        integrity: str,
        timestamp: str,
    ) -> None:
        super().__init__(
            master,
            fg_color="transparent",
        )
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self,
            text=filename,
            font=make_font(13, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(4, 8), pady=4)

        ctk.CTkLabel(
            self,
            text=f"{size_text}  •  {peer_ip}  •  {timestamp}",
            font=make_font(11, mono=True),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=(4, 8), pady=(0, 6))

        badge_color = COLORS["status_success"] if integrity == "SUCCESS" else COLORS["status_danger"]
        ctk.CTkLabel(
            self,
            text=f"SHA-256 {integrity}",
            font=make_font(11, "bold"),
            text_color=badge_color,
            anchor="e",
        ).grid(row=0, column=1, rowspan=2, sticky="e", padx=8)


class PlaceholderScreen(ctk.CTkFrame):
    """Clean placeholder view for secondary screens prior to full wiring."""

    def __init__(self, master: ctk.CTkBaseClass, title: str, description: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=0, column=0, padx=40, pady=40, ipadx=24, ipady=24)

        ctk.CTkLabel(
            card,
            text=title,
            font=make_font(18, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(pady=(16, 6), padx=24)

        ctk.CTkLabel(
            card,
            text=description,
            font=make_font(13),
            text_color=COLORS["text_secondary"],
            wraplength=420,
            justify="center",
        ).pack(pady=(0, 16), padx=24)
