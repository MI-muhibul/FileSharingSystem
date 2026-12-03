"""Fully integrated CustomTkinter application shell for NetBridge."""

from pathlib import Path
from typing import Any, Optional
import customtkinter as ctk

from config.settings import DB_PATH, DEFAULT_PORT, DOWNLOAD_DIR, MAX_CLIENTS
from database.db_manager import DatabaseManager
from gui.active_transfers_view import ActiveTransfersView
from gui.connect_view import ConnectView
from gui.dashboard_view import DashboardView
from gui.devices_view import ConnectedDevicesView
from gui.history_view import TransferHistoryView
from gui.receive_view import ReceiveFilesView
from gui.send_view import SendFilesView
from gui.settings_view import SettingsView
from gui.sidebar import SidebarFrame
from gui.theme import COLORS, NAV_ITEMS, make_font
from gui.widgets import StatusPill
from networking.server import NetBridgeServer
from transfer.manager import TransferManager
from transfer.stats import TransferStats, format_bytes, format_duration
from utils.network_utils import get_local_lan_ip


class NetBridgeApp(ctk.CTk):
    """Main desktop window integrating server, client, transfer engine, stats, and SQLite."""

    def __init__(
        self,
        port: int = DEFAULT_PORT,
        download_dir: Path | str = DOWNLOAD_DIR,
        db_path: Path | str = DB_PATH,
        auto_start_server: bool = True,
    ) -> None:
        super().__init__()
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")

        self.title("NetBridge – Smart LAN File Sharing System")
        self.geometry("1140x720")
        self.minsize(920, 620)
        self.configure(fg_color=COLORS["bg_app"])

        self._port = port
        self._download_dir = Path(download_dir)
        self._local_ip = get_local_lan_ip()
        self._connection_label = "Disconnected"
        self._titles = dict(NAV_ITEMS)
        self._screens: dict[str, ctk.CTkBaseClass] = {}
        self._is_closing = False
        self._last_devices_snapshot: Optional[list[dict[str, Any]]] = None
        self._last_dashboard_state: Optional[dict[str, Any]] = None

        # Core backend services (kept separate from GUI widgets)
        self._db_manager = DatabaseManager(db_path=db_path)

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._sidebar = SidebarFrame(
            self,
            on_navigate=self.navigate_to,
            on_theme_change=self._change_theme,
            initial_screen="dashboard",
        )
        self._sidebar.grid(row=0, column=0, sticky="nsew")

        self._main_area = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self._main_area.grid(row=0, column=1, sticky="nsew")
        self._main_area.grid_rowconfigure(1, weight=1)
        self._main_area.grid_columnconfigure(0, weight=1)

        self._build_top_bar()
        self._build_screens()

        # Wire TransferManager & NetBridgeServer after ActiveTransfersView exists
        self._transfer_manager = TransferManager(
            download_dir=self._download_dir,
            db_manager=self._db_manager,
            on_stats=self._on_backend_transfer_stats,
        )
        self._server = NetBridgeServer(
            port=self._port,
            download_dir=self._download_dir,
            on_client_session=self._transfer_manager.handle_client_session,
        )

        if auto_start_server:
            self._start_server()

        self.navigate_to("dashboard")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(800, self._periodic_sync)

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

    def _build_screens(self) -> None:
        container = ctk.CTkFrame(self._main_area, fg_color="transparent", corner_radius=0)
        container.grid(row=1, column=0, sticky="nsew")
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)

        initial_state = self._collect_dashboard_state()
        self._dashboard_view = DashboardView(
            container,
            initial_state=initial_state,
            on_navigate=self.navigate_to,
            on_toggle_server=self._toggle_server,
        )
        self._screens["dashboard"] = self._dashboard_view

        self._connect_view = ConnectView(
            container,
            on_connection_change=self._on_client_connection_change,
        )
        self._screens["connect"] = self._connect_view

        self._devices_view = ConnectedDevicesView(
            container,
            on_disconnect_client=self._disconnect_remote_client,
            on_refresh=self._refresh_all_views,
        )
        self._screens["devices"] = self._devices_view

        self._active_transfers_view = ActiveTransfersView(
            container,
            on_active_count_change=lambda count: self._sidebar.update_badge("active", count),
            on_cancel_fallback=lambda tid: (
                self._transfer_manager.cancel_transfer(tid) if hasattr(self, "_transfer_manager") else False
            ),
        )
        self._screens["active"] = self._active_transfers_view

        self._send_view = SendFilesView(
            container,
            active_transfers_view=self._active_transfers_view,
            on_navigate_active=lambda: self.navigate_to("active"),
        )
        self._screens["send"] = self._send_view

        self._receive_view = ReceiveFilesView(container, download_dir=self._download_dir)
        self._screens["receive"] = self._receive_view

        self._history_view = TransferHistoryView(container, db_manager=self._db_manager)
        self._screens["history"] = self._history_view

        self._settings_view = SettingsView(
            container,
            on_theme_change=self._change_theme,
            port=self._port,
            download_dir=self._download_dir,
        )
        self._screens["settings"] = self._settings_view

        for screen in self._screens.values():
            screen.grid(row=0, column=0, sticky="nsew")

    def navigate_to(self, key: str) -> None:
        """Switch the active content screen and refresh data-backed views."""
        screen = self._screens.get(key)
        if screen is None:
            return
        if key == "history":
            self._history_view.refresh()
        elif key == "receive":
            self._receive_view.refresh()
        elif key == "devices":
            self._refresh_devices_view()
        screen.tkraise()
        self._sidebar.set_active(key)
        self._page_title.configure(text=self._titles.get(key, "NetBridge"))

    def _change_theme(self, mode: str) -> None:
        """Switch CustomTkinter appearance mode and sync sidebar & settings selectors."""
        ctk.set_appearance_mode(mode)
        self._sidebar.set_theme(mode)
        if hasattr(self, "_settings_view"):
            self._settings_view.set_theme(mode)

    def _start_server(self) -> None:
        if not self._server.is_running:
            try:
                self._server.start(blocking=False)
            except OSError:
                # Port already in use (e.g., second instance on same PC); continue in client mode
                pass
        self._sync_status_pill()
        self._refresh_all_views()

    def _toggle_server(self) -> None:
        """Start or stop the real NetBridgeServer without blocking the GUI."""
        if self._server.is_running:
            self._server.stop()
        else:
            try:
                self._server.start(blocking=False)
            except OSError:
                pass
        self._sync_status_pill()
        self._refresh_all_views()

    def _disconnect_remote_client(self, client_id: str) -> None:
        self._server.disconnect_client(client_id)
        self.after(150, self._refresh_all_views)

    def _on_backend_transfer_stats(self, stats: TransferStats) -> None:
        """Receive TransferStats from TransferManager worker threads safely."""
        self._active_transfers_view.push_stats(stats)

    def _on_client_connection_change(self, connected: bool, label: str) -> None:
        """Update dashboard connection status and available receivers in SendFilesView."""
        self._connection_label = f"Connected ({label})" if connected else label
        self._send_view.set_receivers([label] if connected else [])
        self._dashboard_view.refresh(self._collect_dashboard_state())

    def _periodic_sync(self) -> None:
        """Periodically sync live server clients, active transfers, and SQLite history."""
        if self._is_closing:
            return
        self._refresh_all_views()
        self.after(800, self._periodic_sync)

    def _refresh_all_views(self) -> None:
        self._sync_status_pill()
        self._refresh_devices_view()
        state = self._collect_dashboard_state()
        if state != self._last_dashboard_state:
            self._last_dashboard_state = state
            self._dashboard_view.refresh(state)

    def _refresh_devices_view(self) -> None:
        clients = self._server.get_connected_clients() if hasattr(self, "_server") else []
        if clients != self._last_devices_snapshot:
            self._last_devices_snapshot = clients
            self._sidebar.update_badge("devices", len(clients))
            self._devices_view.update_devices(clients, local_ip=self._local_ip, port=self._port)

    def _collect_dashboard_state(self) -> dict[str, Any]:
        server_running = self._server.is_running if hasattr(self, "_server") else False
        client_count = self._server.get_client_count() if hasattr(self, "_server") else 0

        active_items: list[dict[str, Any]] = []
        if hasattr(self, "_transfer_manager"):
            for snap in self._transfer_manager.get_active_transfers():
                stats_dict = snap.get("stats") or {}
                total_b = int(snap.get("file_size", 0))
                recv_b = int(snap.get("bytes_received", 0))
                pct = float(stats_dict.get("percentage", 0.0))
                cur_bps = int(stats_dict.get("current_speed_bps", 0))
                eta = stats_dict.get("eta_seconds")
                active_items.append(
                    {
                        "filename": snap["filename"],
                        "direction": "DOWNLOAD",
                        "progress": pct / 100.0,
                        "transferred_text": f"{format_bytes(recv_b)} / {format_bytes(total_b)}",
                        "speed_text": f"{format_bytes(cur_bps)}/s",
                        "eta_text": format_duration(eta),
                        "status": snap["status"],
                    }
                )

        recent_history: list[dict[str, Any]] = []
        for rec in self._db_manager.get_history(limit=4):
            ts = str(rec.get("completed_at") or rec.get("started_at") or "")[11:16]
            recent_history.append(
                {
                    "filename": str(rec["filename"]),
                    "size_text": format_bytes(int(rec["file_size"])),
                    "peer_ip": str(rec.get("sender") or "unknown"),
                    "integrity": str(rec.get("verification_result") or "FAILED"),
                    "timestamp": ts or "--:--",
                }
            )

        return {
            "server_running": server_running,
            "local_ip": self._local_ip,
            "port": self._port,
            "connection_status": self._connection_label,
            "connected_clients": client_count,
            "max_clients": MAX_CLIENTS,
            "active_transfers": active_items,
            "recent_history": recent_history,
        }

    def _sync_status_pill(self) -> None:
        if hasattr(self, "_server") and self._server.is_running:
            self._status_pill.set_status(
                f"Server Online • {self._local_ip}:{self._port}",
                tone="success",
            )
        else:
            self._status_pill.set_status("Server Stopped", tone="warning")

    def _on_close(self) -> None:
        """Cleanly shut down client, server, and GUI resources on exit."""
        self._is_closing = True
        self._connect_view.shutdown()
        if hasattr(self, "_server") and self._server.is_running:
            self._server.stop()
        self.destroy()


if __name__ == "__main__":
    app = NetBridgeApp()
    app.mainloop()
