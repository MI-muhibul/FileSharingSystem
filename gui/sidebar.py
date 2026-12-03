"""Persistent left navigation sidebar for NetBridge."""

from typing import Callable
import customtkinter as ctk

from gui.theme import COLORS, NAV_ITEMS, make_font


class SidebarFrame(ctk.CTkFrame):
    """Left navigation rail with brand header, screen links, badges, and theme toggle."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_navigate: Callable[[str], None],
        on_theme_change: Callable[[str], None],
        initial_screen: str = "dashboard",
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            width=230,
            corner_radius=0,
            fg_color=COLORS["bg_sidebar"],
            **kwargs,
        )
        self.grid_propagate(False)
        self._on_navigate = on_navigate
        self._on_theme_change = on_theme_change
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._base_labels: dict[str, str] = {}
        self._active_key = initial_screen

        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()
        self._build_nav_list()
        self._build_footer()
        self.set_active(initial_screen)

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(20, 16))

        ctk.CTkLabel(
            header,
            text="NetBridge",
            font=make_font(20, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="Smart LAN File Sharing",
            font=make_font(11),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

    def _build_nav_list(self) -> None:
        nav_container = ctk.CTkFrame(self, fg_color="transparent")
        nav_container.grid(row=1, column=0, sticky="new", padx=12)
        nav_container.grid_columnconfigure(0, weight=1)

        for idx, (key, label) in enumerate(NAV_ITEMS):
            self._base_labels[key] = label
            btn = ctk.CTkButton(
                nav_container,
                text=label,
                anchor="w",
                height=36,
                corner_radius=8,
                font=make_font(13, "bold"),
                fg_color="transparent",
                hover_color=COLORS["bg_subtle"],
                text_color=COLORS["text_secondary"],
                command=lambda k=key: self._on_navigate(k),
            )
            btn.grid(row=idx, column=0, sticky="ew", pady=2)
            self._nav_buttons[key] = btn

    def _build_footer(self) -> None:
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=16, pady=(8, 18))
        footer.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            footer,
            text="Appearance",
            font=make_font(11, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))

        self._theme_selector = ctk.CTkSegmentedButton(
            footer,
            values=["System", "Dark", "Light"],
            command=self._on_theme_change,
            font=make_font(12, "bold"),
            height=30,
        )
        self._theme_selector.set("Dark")
        self._theme_selector.grid(row=1, column=0, sticky="ew")

    def set_theme(self, mode: str) -> None:
        """Synchronize the sidebar theme segmented button without re-triggering callback."""
        self._theme_selector.set(mode)

    def set_active(self, key: str) -> None:
        """Highlight the currently active navigation item."""
        self._active_key = key
        for item_key, btn in self._nav_buttons.items():
            if item_key == key:
                btn.configure(
                    fg_color=COLORS["accent_primary"],
                    hover_color=COLORS["accent_hover"],
                    text_color="#FFFFFF",
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=COLORS["bg_subtle"],
                    text_color=COLORS["text_secondary"],
                )

    def update_badge(self, key: str, count: int) -> None:
        """Append a live count indicator to a navigation button label."""
        btn = self._nav_buttons.get(key)
        base = self._base_labels.get(key)
        if btn is None or base is None:
            return
        text = f"{base}  ({count})" if count > 0 else base
        btn.configure(text=text)
