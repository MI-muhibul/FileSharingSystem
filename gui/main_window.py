"""Main CustomTkinter application shell for NetBridge."""

from typing import Any
import customtkinter as ctk

from config.settings import DEFAULT_PORT, MAX_CLIENTS
from gui.active_transfers_view import ActiveTransfersView
from gui.connect_view import ConnectView
from gui.dashboard_view import DashboardView
from gui.send_view import SendFilesView
from gui.sidebar import SidebarFrame
from gui.theme import COLORS, NAV_ITEMS, make_font
from gui.widgets import PlaceholderScreen, StatusPill
from utils.network_utils import get_local_lan_ip


def build_mock_dashboard_state() -> dict[str, Any]:
    """Return realistic mock data for initial dashboard rendering without socket I/O."""
    return {
        "server_running": True,
        "local_ip": get_local_lan_ip(),
        "port": DEFAULT_PORT,
        "connection_status": "Connected (192.168.0.105)",
        "connected_clients": 3,
        "max_clients": MAX_CLIENTS,
        "active_transfers": [
            {
                "filename": "lecture_recording.mp4",
                "direction": "UPLOAD",
                "progress": 0.68,
                "transferred_text": "174.1 MB / 256.0 MB",
                "speed_text": "42.5 MB/s",
                "eta_text": "00:02",
                "status": "IN_PROGRESS",
            },
            {
                "filename": "dataset_v2.zip",
                "direction": "DOWNLOAD",
                "progress": 0.34,
                "transferred_text": "34.0 MB / 100.0 MB",
                "speed_text": "28.1 MB/s",
                "eta_text": "00:03",
                "status": "IN_PROGRESS",
            },
        ],
        "recent_history": [
            {
                "filename": "project_proposal.pdf",
                "size_text": "4.20 MB",
                "peer_ip": "192.168.0.104",
                "integrity": "SUCCESS",
                "timestamp": "14:42",
            },
            {
                "filename": "architecture_diagram.png",
                "size_text": "1.85 MB",
                "peer_ip": "192.168.0.105",
                "integrity": "SUCCESS",
                "timestamp": "14:15",
            },
            {
                "filename": "corrupted_archive.tar",
                "size_text": "12.40 MB",
                "peer_ip": "192.168.0.108",
                "integrity": "FAILED",
                "timestamp": "13:50",
            },
        ],
    }


class NetBridgeApp(ctk.CTk):
    """Main desktop window coordinating sidebar navigation, theme switching, and views."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")

        self.title("NetBridge – Smart LAN File Sharing System")
        self.geometry("1140x720")
        self.minsize(920, 620)
        self.configure(fg_color=COLORS["bg_app"])

        self._state = build_mock_dashboard_state()
        self._titles = dict(NAV_ITEMS)
        self._screens: dict[str, ctk.CTkBaseClass] = {}

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._sidebar = SidebarFrame(
            self,
            on_navigate=self.navigate_to,
            on_theme_change=self._change_theme,
            initial_screen="dashboard",
        )
        self._sidebar.grid(row=0, column=0, sticky="nsew")
        self._sidebar.update_badge("devices", self._state["connected_clients"])
        self._sidebar.update_badge("active", len(self._state["active_transfers"]))

        self._main_area = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self._main_area.grid(row=0, column=1, sticky="nsew")
        self._main_area.grid_rowconfigure(1, weight=1)
        self._main_area.grid_columnconfigure(0, weight=1)

        self._build_top_bar()
        self._build_screens()
        self.navigate_to("dashboard")
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_top_bar(self) -> None:
        top_bar = ctk.CTkFrame(
            self._main_area,
            height=56,
            corner_radius=0,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
        )
        top_bar.grid(row=0, column=0, sticky="ew")
        top_bar.grid_propagate(False)
        top_bar.grid_columnconfigure(0, weight=1)

        self._page_title = ctk.CTkLabel(
            top_bar,
            text="Dashboard",
            font=make_font(18, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        )
        self._page_title.grid(row=0, column=0, sticky="w", padx=24, pady=12)

        self._status_pill = StatusPill(top_bar)
        self._status_pill.grid(row=0, column=1, sticky="e", padx=24, pady=12)
        self._sync_status_pill()

    def _build_screens(self) -> None:
        container = ctk.CTkFrame(self._main_area, fg_color="transparent", corner_radius=0)
        container.grid(row=1, column=0, sticky="nsew")
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)

        self._dashboard_view = DashboardView(
            container,
            initial_state=self._state,
            on_navigate=self.navigate_to,
            on_toggle_server=self._toggle_mock_server,
        )
        self._screens["dashboard"] = self._dashboard_view

        self._connect_view = ConnectView(
            container,
            on_connection_change=self._on_client_connection_change,
        )
        self._screens["connect"] = self._connect_view

        self._active_transfers_view = ActiveTransfersView(
            container,
            on_active_count_change=lambda count: self._sidebar.update_badge("active", count),
        )
        self._screens["active"] = self._active_transfers_view

        self._send_view = SendFilesView(
            container,
            active_transfers_view=self._active_transfers_view,
            on_navigate_active=lambda: self.navigate_to("active"),
        )
        self._screens["send"] = self._send_view

        placeholders = {
            "devices": "View all LAN peers currently connected to your NetBridge server.",
            "receive": "Configure auto-accept rules, destination folder, and pending incoming offers.",
            "history": "Search and inspect past transfer records and SHA-256 verification results.",
            "settings": "Customize appearance, server port, chunk size, and download directory.",
        }
        for key, desc in placeholders.items():
            self._screens[key] = PlaceholderScreen(container, self._titles[key], desc)

        for screen in self._screens.values():
            screen.grid(row=0, column=0, sticky="nsew")

    def navigate_to(self, key: str) -> None:
        """Switch the active content screen and update sidebar/header state."""
        screen = self._screens.get(key)
        if screen is None:
            return
        screen.tkraise()
        self._sidebar.set_active(key)
        self._page_title.configure(text=self._titles.get(key, "NetBridge"))

    def _change_theme(self, mode: str) -> None:
        """Switch CustomTkinter appearance mode between System, Dark, and Light."""
        ctk.set_appearance_mode(mode)

    def _toggle_mock_server(self) -> None:
        """Toggle mock server state in the UI without performing socket I/O."""
        self._state["server_running"] = not self._state["server_running"]
        self._dashboard_view.refresh(self._state)
        self._sync_status_pill()

    def _on_client_connection_change(self, connected: bool, label: str) -> None:
        """Update dashboard connection status and available receivers in SendFilesView."""
        self._state["connection_status"] = f"Connected ({label})" if connected else label
        self._dashboard_view.refresh(self._state)
        self._send_view.set_receivers([label] if connected else [])

    def _on_close(self) -> None:
        """Cleanly shut down active client connections before closing the window."""
        self._connect_view.shutdown()
        self.destroy()

    def _sync_status_pill(self) -> None:
        if self._state["server_running"]:
            self._status_pill.set_status(
                f"Server Online • {self._state['local_ip']}:{self._state['port']}",
                tone="success",
            )
        else:
            self._status_pill.set_status("Server Stopped", tone="warning")


if __name__ == "__main__":
    app = NetBridgeApp()
    app.mainloop()