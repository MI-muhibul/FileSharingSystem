"""Connected Devices screen displaying live peers attached to NetBridgeServer."""

from typing import Any, Callable
import customtkinter as ctk

from config.settings import MAX_CLIENTS
from gui.theme import COLORS, make_font


class ConnectedDevicesView(ctk.CTkFrame):
    """Displays currently connected LAN clients and allows disconnecting individual peers."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_disconnect_client: Callable[[str], None],
        on_refresh: Callable[[], None],
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._on_disconnect_client = on_disconnect_client
        self._on_refresh = on_refresh

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        header.grid_columnconfigure(0, weight=1)

        self._count_lbl = ctk.CTkLabel(
            header,
            text=f"0 / {MAX_CLIENTS} Connected Devices",
            font=make_font(14, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        )
        self._count_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            header,
            text="Refresh",
            width=90,
            height=30,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(12, "bold"),
            command=self._on_refresh,
        ).grid(row=0, column=1, sticky="e")

        self._scroll = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0)
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 20))
        self._scroll.grid_columnconfigure(0, weight=1)

        self.update_devices([], local_ip="127.0.0.1", port=5001)

    def update_devices(self, clients: list[dict[str, Any]], local_ip: str, port: int) -> None:
        """Render the current list of connected client records."""
        self._count_lbl.configure(text=f"{len(clients)} / {MAX_CLIENTS} Connected Devices")

        for widget in self._scroll.winfo_children():
            widget.destroy()

        if not clients:
            ctk.CTkLabel(
                self._scroll,
                text=f"No devices connected. Peers can connect to {local_ip}:{port}",
                font=make_font(13),
                text_color=COLORS["text_secondary"],
            ).grid(row=0, column=0, pady=40)
            return

        for idx, client in enumerate(clients):
            card = ctk.CTkFrame(
                self._scroll,
                fg_color=COLORS["bg_card"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=10,
            )
            card.grid(row=idx, column=0, sticky="ew", pady=(0, 8))
            card.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                card,
                text="●",
                font=make_font(12, "bold"),
                text_color=COLORS["status_success"],
            ).grid(row=0, column=0, padx=(14, 8), pady=12)

            cid = str(client["client_id"])
            ctk.CTkLabel(
                card,
                text=f"[{cid}]  {client['ip']}:{client['port']}",
                font=make_font(13, "bold", mono=True),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).grid(row=0, column=1, sticky="w", pady=12)

            ctk.CTkLabel(
                card,
                text=str(client["connected_at"])[:19].replace("T", " "),
                font=make_font(11, mono=True),
                text_color=COLORS["text_secondary"],
            ).grid(row=0, column=2, padx=12, pady=12)

            ctk.CTkButton(
                card,
                text="Disconnect",
                width=94,
                height=28,
                corner_radius=6,
                fg_color=COLORS["status_danger"],
                hover_color="#B91C1C",
                font=make_font(12, "bold"),
                command=lambda c=cid: self._on_disconnect_client(c),
            ).grid(row=0, column=3, padx=(0, 14), pady=10)
