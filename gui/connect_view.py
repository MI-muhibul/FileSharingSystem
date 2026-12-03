"""NetBridge Connection Management screen integrated with NetBridgeClient."""

from datetime import datetime
import queue
import threading
from typing import Any, Callable, Optional
import customtkinter as ctk

from config.settings import DEFAULT_PORT
from gui.theme import COLORS, make_font
from gui.widgets import StatusPill
from networking.client import NetBridgeClient
from utils.network_utils import get_local_lan_ip, validate_ipv4, validate_port


class ConnectView(ctk.CTkScrollableFrame):
    """Connection management screen with background TCP threads and queue/after() UI updates."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_connection_change: Optional[Callable[[bool, str], None]] = None,
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._on_connection_change = on_connection_change
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._client: Optional[NetBridgeClient] = None
        self._last_endpoint: Optional[tuple[str, int]] = None
        self._connected_devices: list[dict[str, str]] = []
        self._is_busy = False

        self.grid_columnconfigure(0, weight=1)
        self._build_local_info_card()
        self._build_connection_card()
        self._build_devices_card()

        # Start thread-safe UI queue polling on the Tkinter main thread
        self.after(50, self._poll_ui_queue)

    def _build_local_info_card(self) -> None:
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
            text="This Device (Local LAN)",
            font=make_font(12, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))

        local_ip = get_local_lan_ip()
        ctk.CTkLabel(
            card,
            text=f"Local IPv4: {local_ip}",
            font=make_font(16, "bold", mono=True),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))

        self._conn_pill = StatusPill(card, text="Disconnected", tone="warning")
        self._conn_pill.grid(row=0, column=1, rowspan=2, sticky="e", padx=16, pady=12)

    def _build_connection_card(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=12,
        )
        card.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 16))
        card.grid_columnconfigure(0, weight=3)
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Connect to NetBridge Server",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 12))

        ctk.CTkLabel(
            card,
            text="Server IPv4 Address",
            font=make_font(12, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=(16, 8), pady=(0, 4))

        ctk.CTkLabel(
            card,
            text="Port",
            font=make_font(12, "bold"),
            text_color=COLORS["text_secondary"],
            anchor="w",
        ).grid(row=1, column=1, sticky="w", padx=(8, 16), pady=(0, 4))

        self._ip_entry = ctk.CTkEntry(
            card,
            placeholder_text="e.g. 192.168.1.100",
            height=36,
            corner_radius=8,
            font=make_font(13, mono=True),
        )
        self._ip_entry.insert(0, "127.0.0.1")
        self._ip_entry.grid(row=2, column=0, sticky="ew", padx=(16, 8), pady=(0, 12))

        self._port_entry = ctk.CTkEntry(
            card,
            placeholder_text=str(DEFAULT_PORT),
            height=36,
            corner_radius=8,
            font=make_font(13, mono=True),
        )
        self._port_entry.insert(0, str(DEFAULT_PORT))
        self._port_entry.grid(row=2, column=1, sticky="ew", padx=(8, 16), pady=(0, 12))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 12))

        self._connect_btn = ctk.CTkButton(
            btn_row,
            text="Connect",
            height=36,
            corner_radius=8,
            fg_color=COLORS["accent_primary"],
            hover_color=COLORS["accent_hover"],
            font=make_font(13, "bold"),
            command=self.connect_clicked,
        )
        self._connect_btn.pack(side="left", padx=(0, 8))

        self._disconnect_btn = ctk.CTkButton(
            btn_row,
            text="Disconnect",
            height=36,
            corner_radius=8,
            fg_color=COLORS["status_danger"],
            hover_color="#B91C1C",
            font=make_font(13, "bold"),
            state="disabled",
            command=self.disconnect_clicked,
        )
        self._disconnect_btn.pack(side="left", padx=(0, 8))

        self._reconnect_btn = ctk.CTkButton(
            btn_row,
            text="Reconnect",
            height=36,
            corner_radius=8,
            fg_color=COLORS["bg_subtle"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            font=make_font(13, "bold"),
            state="disabled",
            command=self.reconnect_clicked,
        )
        self._reconnect_btn.pack(side="left")

        self._feedback_lbl = ctk.CTkLabel(
            card,
            text="",
            font=make_font(12),
            text_color=COLORS["status_danger"],
            anchor="w",
            wraplength=640,
        )
        self._feedback_lbl.grid(row=4, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 12))

    def _build_devices_card(self) -> None:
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
            text="Connected Devices",
            font=make_font(15, "bold"),
            text_color=COLORS["text_primary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 8))

        self._devices_list = ctk.CTkFrame(card, fg_color="transparent")
        self._devices_list.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 14))
        self._devices_list.grid_columnconfigure(0, weight=1)
        self._render_devices()

    def connect_clicked(self) -> None:
        """Validate endpoint inputs and initiate connection in a background thread."""
        if self._is_busy:
            return
        endpoint = self._parse_endpoint()
        if endpoint is None:
            return
        host, port = endpoint
        self._start_connect_thread(host, port, is_reconnect=False)

    def disconnect_clicked(self) -> None:
        """Disconnect active TCP client in a background thread."""
        if self._is_busy or self._client is None:
            return
        self._set_busy(True, "Disconnecting...", "warning")
        client = self._client
        threading.Thread(
            target=self._disconnect_worker,
            args=(client,),
            name="GuiDisconnectWorker",
            daemon=True,
        ).start()

    def reconnect_clicked(self) -> None:
        """Disconnect if needed and reconnect to the last or entered server endpoint."""
        if self._is_busy:
            return
        endpoint = self._parse_endpoint() or self._last_endpoint
        if endpoint is None:
            self._show_error("Enter a valid IPv4 address and port to reconnect.")
            return
        host, port = endpoint
        self._start_connect_thread(host, port, is_reconnect=True)

    def _parse_endpoint(self) -> Optional[tuple[str, int]]:
        host = self._ip_entry.get().strip()
        port_raw = self._port_entry.get().strip()

        if not validate_ipv4(host):
            self._show_error(f"Invalid IPv4 address: '{host}'. Example: 192.168.1.100")
            return None
        try:
            port = int(port_raw)
        except ValueError:
            self._show_error(f"Invalid port number: '{port_raw}'. Must be 1–65535.")
            return None
        if not validate_port(port):
            self._show_error(f"Port {port} is out of range. Must be between 1 and 65535.")
            return None

        self._clear_feedback()
        return host, port

    def _start_connect_thread(self, host: str, port: int, is_reconnect: bool) -> None:
        self._last_endpoint = (host, port)
        status_text = f"Reconnecting to {host}:{port}..." if is_reconnect else f"Connecting to {host}:{port}..."
        self._set_busy(True, status_text, "warning")

        old_client = self._client
        threading.Thread(
            target=self._connect_worker,
            args=(host, port, old_client),
            name="GuiConnectWorker",
            daemon=True,
        ).start()

    def _connect_worker(self, host: str, port: int, old_client: Optional[NetBridgeClient]) -> None:
        if old_client is not None and old_client.is_connected:
            old_client.disconnect()

        client = NetBridgeClient(
            host=host,
            port=port,
            connect_timeout=5.0,
            on_disconnect=lambda reason: self._ui_queue.put(("unexpected_disconnect", reason)),
        )
        try:
            client.connect(start_receiver=True)
            self._ui_queue.put(("connected", (client, host, port)))
        except TimeoutError:
            self._ui_queue.put(("connect_error", f"Connection to {host}:{port} timed out."))
        except ConnectionRefusedError:
            self._ui_queue.put(("connect_error", f"Connection refused by {host}:{port}. Is the server running?"))
        except OSError as exc:
            self._ui_queue.put(("connect_error", f"Network error connecting to {host}:{port}: {exc}"))

    def _disconnect_worker(self, client: NetBridgeClient) -> None:
        client.disconnect()
        self._ui_queue.put(("disconnected", None))

    def _poll_ui_queue(self) -> None:
        """Drain background network events on the Tkinter main thread."""
        try:
            while True:
                event, payload = self._ui_queue.get_nowait()
                self._handle_ui_event(event, payload)
        except queue.Empty:
            pass
        self.after(50, self._poll_ui_queue)

    def _handle_ui_event(self, event: str, payload: Any) -> None:
        if event == "connected":
            client, host, port = payload
            self._client = client
            self._is_busy = False
            self._conn_pill.set_status(f"Connected • {host}:{port}", tone="success")
            self._show_info(f"Connected to NetBridge server at {host}:{port}.")
            self._connected_devices = [
                {
                    "name": "NetBridge Server",
                    "endpoint": f"{host}:{port}",
                    "connected_at": datetime.now().strftime("%H:%M:%S"),
                }
            ]
            self._render_devices()
            self._update_buttons(connected=True)
            if self._on_connection_change is not None:
                self._on_connection_change(True, f"{host}:{port}")

        elif event == "connect_error":
            self._client = None
            self._is_busy = False
            self._conn_pill.set_status("Connection Failed", tone="danger")
            self._show_error(str(payload))
            self._connected_devices = []
            self._render_devices()
            self._update_buttons(connected=False)
            if self._on_connection_change is not None:
                self._on_connection_change(False, "Disconnected")

        elif event == "disconnected":
            self._client = None
            self._is_busy = False
            self._conn_pill.set_status("Disconnected", tone="warning")
            self._show_info("Disconnected cleanly.")
            self._connected_devices = []
            self._render_devices()
            self._update_buttons(connected=False)
            if self._on_connection_change is not None:
                self._on_connection_change(False, "Disconnected")

        elif event == "unexpected_disconnect":
            self._client = None
            self._is_busy = False
            self._conn_pill.set_status("Connection Lost", tone="danger")
            self._show_error(f"Disconnected: {payload}")
            self._connected_devices = []
            self._render_devices()
            self._update_buttons(connected=False)
            if self._on_connection_change is not None:
                self._on_connection_change(False, "Connection Lost")

    def _render_devices(self) -> None:
        for widget in self._devices_list.winfo_children():
            widget.destroy()

        if not self._connected_devices:
            ctk.CTkLabel(
                self._devices_list,
                text="No connected devices. Enter a server IPv4 and port above to connect.",
                font=make_font(12),
                text_color=COLORS["text_secondary"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", pady=6)
            return

        for idx, dev in enumerate(self._connected_devices):
            row = ctk.CTkFrame(
                self._devices_list,
                fg_color=COLORS["bg_app"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=8,
            )
            row.grid(row=idx, column=0, sticky="ew", pady=(0, 8))
            row.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                row,
                text="●",
                font=make_font(12, "bold"),
                text_color=COLORS["status_success"],
            ).grid(row=0, column=0, padx=(12, 6), pady=10)

            ctk.CTkLabel(
                row,
                text=f"{dev['name']}  ({dev['endpoint']})",
                font=make_font(13, "bold", mono=True),
                text_color=COLORS["text_primary"],
                anchor="w",
            ).grid(row=0, column=1, sticky="w", pady=10)

            ctk.CTkLabel(
                row,
                text=f"Since {dev['connected_at']}",
                font=make_font(11),
                text_color=COLORS["text_secondary"],
            ).grid(row=0, column=2, sticky="e", padx=12, pady=10)

    def _set_busy(self, busy: bool, status_text: str, tone: str) -> None:
        self._is_busy = busy
        self._conn_pill.set_status(status_text, tone=tone)
        self._connect_btn.configure(state="disabled")
        self._disconnect_btn.configure(state="disabled")
        self._reconnect_btn.configure(state="disabled")

    def _update_buttons(self, connected: bool) -> None:
        self._connect_btn.configure(state="disabled" if connected else "normal")
        self._disconnect_btn.configure(state="normal" if connected else "disabled")
        can_reconnect = self._last_endpoint is not None or connected
        self._reconnect_btn.configure(state="normal" if can_reconnect else "disabled")

    def _show_error(self, message: str) -> None:
        self._feedback_lbl.configure(text=message, text_color=COLORS["status_danger"])

    def _show_info(self, message: str) -> None:
        self._feedback_lbl.configure(text=message, text_color=COLORS["status_success"])

    def _clear_feedback(self) -> None:
        self._feedback_lbl.configure(text="")

    def shutdown(self) -> None:
        """Cleanly disconnect any active client on application exit."""
        if self._client is not None and self._client.is_connected:
            self._client.disconnect()
