"""Main Dashboard overview screen for NetBridge (mock data, no socket I/O)."""

from typing import Any, Callable
import customtkinter as ctk

from gui.theme import COLORS, make_font
from gui.widgets import HistoryRow, StatCard, TransferProgressRow


class DashboardView(ctk.CTkScrollableFrame):
    """Responsive overview screen showing LAN IP, server/client state, transfers, and history."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        initial_state: dict[str, Any],
        on_navigate: Callable[[str], None],
        on_toggle_server: Callable[[], None],
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color="transparent",
            corner_radius=0,
            **kwargs,
        )
        self._on_navigate = on_navigate
        self._on_toggle_server = on_toggle_server

        self.grid_columnconfigure(0, weight=1)

        self._build_kpi_row(initial_state)
        self._build_quick_actions()
        self._build_lower_grid(initial_state)

    def _build_kpi_row(self, state: dict[str, Any]) -> None:
        kpi_frame = ctk.CTkFrame(self, fg_color="transparent")
        kpi_frame.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 16))
        for col in range(4):
            kpi_frame.grid_columnconfigure(col, weight=1, uniform="kpi")

        server_running = state["server_running"]
        self._server_card = StatCard(
            kpi_frame,
            title="SERVER STATUS",
            value="Online" if server_running else "Stopped",
            subtitle=f"Listening on :{state['port']}" if server_running else "Not listening",
            action_text="Stop Server" if server_running else "Start Server",
            on_action=self._on_toggle_server,
        )
        self._server_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self._ip_card = StatCard(
            kpi_frame,
            title="LOCAL IPV4 ADDRESS",
            value=state["local_ip"],
            subtitle=f"Port {state['port']} • LAN Ready",
            action_text="Connect Peer",
            on_action=lambda: self._on_navigate("connect"),
        )
        self._ip_card.grid(row=0, column=1, sticky="nsew", padx=8)

        self._clients_card = StatCard(
            kpi_frame,
            title="CONNECTED CLIENTS",
            value=f"{state['connected_clients']} / {state['max_clients']}",
            subtitle=f"Client Link: {state['connection_status']}",
            action_text="View Devices →",
            on_action=lambda: self._on_navigate("devices"),
        )
        self._clients_card.grid(row=0, column=2, sticky="nsew", padx=8)

        self._transfers_card = StatCard(
            kpi_frame,
            title="ACTIVE TRANSFERS",
            value=str(len(state["active_transfers"])),
            subtitle="Simultaneous streams",
            action_text="Open Transfers →",
            on_action=lambda: self._on_navigate("active"),
        )
        self._transfers_card.grid(row=0, column=3, sticky="nsew", padx=(8, 0))

    def _build_quick_actions(self) -> None:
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
            text="Quick Actions",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 10))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 16))

        ctk.CTkButton(
            btn_row,
            text="Send Files",
            height=36,
            corner_radius=8,
            fg_color=COLORS["accent_primary"],
            hover_color=COLORS["accent_hover"],
            font=make_font(13, "bold"),
            command=lambda: self._on_navigate("send"),
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            btn_row,
            text="Connect to Server",
            height=36,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(13, "bold"),
            command=lambda: self._on_navigate("connect"),
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            btn_row,
            text="Receive Settings",
            height=36,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(13, "bold"),
            command=lambda: self._on_navigate("receive"),
        ).pack(side="left")

    def _build_lower_grid(self, state: dict[str, Any]) -> None:
        lower = ctk.CTkFrame(self, fg_color="transparent")
        lower.grid(row=2, column=0, sticky="nsew", padx=24, pady=(0, 24))
        lower.grid_columnconfigure(0, weight=1, uniform="lower")
        lower.grid_columnconfigure(1, weight=1, uniform="lower")

        # Left: Active Transfers Preview
        active_card = ctk.CTkFrame(
            lower,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        active_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        active_card.grid_columnconfigure(0, weight=1)

        header_l = ctk.CTkFrame(active_card, fg_color="transparent")
        header_l.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 10))
        header_l.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header_l,
            text="Active Transfers",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            header_l,
            text="View All →",
            width=80,
            height=26,
            fg_color="transparent",
            hover_color=COLORS["bg_subtle"],
            text_color=COLORS["accent_primary"],
            font=make_font(12, "bold"),
            command=lambda: self._on_navigate("active"),
        ).grid(row=0, column=1, sticky="e")

        self._active_list = ctk.CTkFrame(active_card, fg_color="transparent")
        self._active_list.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 14))
        self._active_list.grid_columnconfigure(0, weight=1)

        # Right: Recent Transfer History
        hist_card = ctk.CTkFrame(
            lower,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        hist_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        hist_card.grid_columnconfigure(0, weight=1)

        header_r = ctk.CTkFrame(hist_card, fg_color="transparent")
        header_r.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 10))
        header_r.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header_r,
            text="Recent Transfer History",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            header_r,
            text="Full History →",
            width=95,
            height=26,
            fg_color="transparent",
            hover_color=COLORS["bg_subtle"],
            text_color=COLORS["accent_primary"],
            font=make_font(12, "bold"),
            command=lambda: self._on_navigate("history"),
        ).grid(row=0, column=1, sticky="e")

        self._history_list = ctk.CTkFrame(hist_card, fg_color="transparent")
        self._history_list.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 14))
        self._history_list.grid_columnconfigure(0, weight=1)

        self.refresh(state)

    def refresh(self, state: dict[str, Any]) -> None:
        """Re-render KPI cards, active transfers, and recent history from a state snapshot."""
        server_running = state["server_running"]
        self._server_card.update_values(
            value="Online" if server_running else "Stopped",
            subtitle=f"Listening on :{state['port']}" if server_running else "Not listening",
            action_text="Stop Server" if server_running else "Start Server",
        )
        self._ip_card.update_values(
            value=state["local_ip"],
            subtitle=f"Port {state['port']} • LAN Ready",
        )
        self._clients_card.update_values(
            value=f"{state['connected_clients']} / {state['max_clients']}",
            subtitle=f"Client Link: {state['connection_status']}",
        )
        self._transfers_card.update_values(value=str(len(state["active_transfers"])))

        for widget in self._active_list.winfo_children():
            widget.destroy()
        for idx, item in enumerate(state["active_transfers"]):
            row = TransferProgressRow(
                self._active_list,
                filename=item["filename"],
                direction=item["direction"],
                progress=item["progress"],
                transferred_text=item["transferred_text"],
                speed_text=item["speed_text"],
                eta_text=item["eta_text"],
                status=item["status"],
            )
            row.grid(row=idx, column=0, sticky="ew", pady=(0, 8))

        for widget in self._history_list.winfo_children():
            widget.destroy()
        for idx, entry in enumerate(state["recent_history"]):
            row = HistoryRow(
                self._history_list,
                filename=entry["filename"],
                size_text=entry["size_text"],
                peer_ip=entry["peer_ip"],
                integrity=entry["integrity"],
                timestamp=entry["timestamp"],
            )
            row.grid(row=idx, column=0, sticky="ew", pady=(0, 6))
