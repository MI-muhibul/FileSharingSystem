"""NetBridge TCP Server implementation for multi-client LAN connections."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import socket
import threading
import uuid
from typing import Any, Callable, Optional

from config.settings import (
    ACCEPT_TIMEOUT,
    CLIENT_TIMEOUT,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DOWNLOAD_DIR,
    LISTEN_BACKLOG,
    MAX_CLIENTS,
)
from networking.protocol import (
    FrameType,
    MessageType,
    PROTOCOL_VERSION,
    ProtocolError,
    receive_frame,
    send_control_message,
)
from transfer import TransferCancelledError, TransferError
from transfer.manager import TransferManager
from transfer.receiver import FileReceiver
from utils.logger import get_logger
from utils.network_utils import get_local_lan_ip, validate_port


@dataclass
class ClientRecord:
    """Metadata for a currently connected peer."""

    client_id: str
    socket: socket.socket
    address: tuple[str, int]
    connected_at: str
    thread: threading.Thread


class NetBridgeServer:
    """Multithreaded TCP server that accepts LAN peers and dispatches worker threads."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        backlog: int = LISTEN_BACKLOG,
        max_clients: int = MAX_CLIENTS,
        client_timeout: float = CLIENT_TIMEOUT,
        download_dir: Path | str = DOWNLOAD_DIR,
        on_client_data: Optional[Callable[[str, bytes, socket.socket], None]] = None,
        on_client_session: Optional[
            Callable[[str, socket.socket, tuple[str, int], threading.Event], None]
        ] = None,
        allowed_ips: Optional[set[str]] = None,
    ) -> None:
        if not validate_port(port):
            raise ValueError(f"Invalid TCP port: {port}. Must be between 1 and 65535.")

        self.host = host
        self.port = port
        self.backlog = backlog
        self.max_clients = max_clients
        self.client_timeout = client_timeout
        self.download_dir = Path(download_dir)
        self.on_client_data = on_client_data
        self.on_client_session = on_client_session
        self.allowed_ips = allowed_ips

        self.logger = get_logger("netbridge.server")
        self.transfer_manager = TransferManager()
        self._server_socket: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._shutdown_event = threading.Event()

        # Thread-safe registry of active client connections
        self._clients_lock = threading.Lock()
        self._connected_clients: dict[str, ClientRecord] = {}

    @property
    def is_running(self) -> bool:
        """Return True if the server socket is active and not shutting down."""
        return self._server_socket is not None and not self._shutdown_event.is_set()

    def start(self, blocking: bool = False) -> None:
        """Bind, listen, and begin accepting incoming TCP connections."""
        if self._server_socket is not None:
            self.logger.warning("Server is already running on %s:%d", self.host, self.port)
            return

        self._shutdown_event.clear()

        try:
            srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv_sock.settimeout(ACCEPT_TIMEOUT)
            srv_sock.bind((self.host, self.port))
            srv_sock.listen(self.backlog)
            self._server_socket = srv_sock
        except OSError as exc:
            self.logger.error("Failed to start server on %s:%d: %s", self.host, self.port, exc)
            self._close_socket_safely(locals().get("srv_sock"))
            raise

        lan_ip = get_local_lan_ip()
        self.logger.info(
            "NetBridge TCP Server listening on %s:%d (LAN IP: %s:%d)",
            self.host,
            self.port,
            lan_ip,
            self.port,
        )

        if blocking:
            self._accept_loop()
        else:
            self._accept_thread = threading.Thread(
                target=self._accept_loop,
                name="ServerAcceptThread",
                daemon=True,
            )
            self._accept_thread.start()

    def _accept_loop(self) -> None:
        """Continuously accept incoming connections without blocking shutdown."""
        assert self._server_socket is not None

        while not self._shutdown_event.is_set():
            try:
                client_sock, client_addr = self._server_socket.accept()
            except socket.timeout:
                # Periodic wakeup so we can check _shutdown_event
                continue
            except OSError as exc:
                if self._shutdown_event.is_set():
                    break
                self.logger.error("Accept loop socket error: %s", exc)
                break

            if self.allowed_ips is not None and client_addr[0] not in self.allowed_ips:
                self.logger.warning(
                    "Unauthorized connection attempt rejected from %s:%d.",
                    client_addr[0],
                    client_addr[1],
                )
                self._close_socket_safely(client_sock)
                continue

            with self._clients_lock:
                if len(self._connected_clients) >= self.max_clients:
                    self.logger.warning(
                        "Connection from %s:%d rejected: max clients (%d) reached.",
                        client_addr[0],
                        client_addr[1],
                        self.max_clients,
                    )
                    self._close_socket_safely(client_sock)
                    continue

            client_id = str(uuid.uuid4())[:8]
            worker = threading.Thread(
                target=self._handle_client,
                args=(client_id, client_sock, client_addr),
                name=f"ClientWorker-{client_id}",
                daemon=True,
            )

            self._register_client(client_id, client_sock, client_addr, worker)
            worker.start()

        self.logger.info("Accept loop exited.")

    def _register_client(
        self,
        client_id: str,
        client_sock: socket.socket,
        client_addr: tuple[str, int],
        worker: threading.Thread,
    ) -> None:
        """Add a newly accepted client to the thread-safe registry."""
        record = ClientRecord(
            client_id=client_id,
            socket=client_sock,
            address=client_addr,
            connected_at=datetime.now(timezone.utc).isoformat(),
            thread=worker,
        )
        with self._clients_lock:
            self._connected_clients[client_id] = record
            active_count = len(self._connected_clients)

        self.logger.info(
            "Client connected [id=%s, addr=%s:%d] | Active clients: %d",
            client_id,
            client_addr[0],
            client_addr[1],
            active_count,
        )

    def _unregister_client(self, client_id: str) -> None:
        """Remove a disconnected client from the thread-safe registry."""
        with self._clients_lock:
            removed = self._connected_clients.pop(client_id, None)
            active_count = len(self._connected_clients)

        if removed is not None:
            self.logger.info(
                "Client disconnected [id=%s, addr=%s:%d] | Active clients: %d",
                client_id,
                removed.address[0],
                removed.address[1],
                active_count,
            )

    def _handle_client(
        self,
        client_id: str,
        client_sock: socket.socket,
        client_addr: tuple[str, int],
    ) -> None:
        """Worker thread loop that services a single connected client."""
        client_sock.settimeout(self.client_timeout)

        try:
            if self.on_client_session is not None:
                self.on_client_session(client_id, client_sock, client_addr, self._shutdown_event)
                return

            while not self._shutdown_event.is_set():
                try:
                    data = client_sock.recv(4096)
                except socket.timeout:
                    self.logger.warning(
                        "Client [id=%s, addr=%s:%d] timed out after %.1fs of inactivity.",
                        client_id,
                        client_addr[0],
                        client_addr[1],
                        self.client_timeout,
                    )
                    break

                if not data:
                    # Empty bytes means the remote peer closed the TCP connection cleanly
                    self.logger.info(
                        "Client [id=%s, addr=%s:%d] closed connection (EOF).",
                        client_id,
                        client_addr[0],
                        client_addr[1],
                    )
                    break

                self.logger.info(
                    "Received %d bytes from [id=%s, addr=%s:%d]",
                    len(data),
                    client_id,
                    client_addr[0],
                    client_addr[1],
                )

                if self.on_client_data is not None:
                    self.on_client_data(client_id, data, client_sock)
                else:
                    # Default acknowledgment when running standalone without protocol handler
                    client_sock.sendall(b"ACK:" + data)

        except (ConnectionResetError, BrokenPipeError) as exc:
            self.logger.warning(
                "Client [id=%s, addr=%s:%d] connection dropped: %s",
                client_id,
                client_addr[0],
                client_addr[1],
                exc,
            )
        except OSError as exc:
            if not self._shutdown_event.is_set():
                self.logger.error(
                    "Socket error with client [id=%s, addr=%s:%d]: %s",
                    client_id,
                    client_addr[0],
                    client_addr[1],
                    exc,
                )
        except Exception as exc:
            self.logger.exception(
                "Unexpected error handling client [id=%s, addr=%s:%d]: %s",
                client_id,
                client_addr[0],
                client_addr[1],
                exc,
            )
        finally:
            self._close_socket_safely(client_sock)
            self._unregister_client(client_id)

    def get_connected_clients(self) -> list[dict[str, str | int]]:
        """Return a thread-safe snapshot of currently connected clients."""
        with self._clients_lock:
            return [
                {
                    "client_id": rec.client_id,
                    "ip": rec.address[0],
                    "port": rec.address[1],
                    "connected_at": rec.connected_at,
                }
                for rec in self._connected_clients.values()
            ]

    def get_client_count(self) -> int:
        """Return the number of currently connected clients."""
        with self._clients_lock:
            return len(self._connected_clients)

    def disconnect_client(self, client_id: str) -> bool:
        """Close an active client's socket so its worker thread exits cleanly."""
        with self._clients_lock:
            record = self._connected_clients.get(client_id)
        if record is None:
            return False
        self._close_socket_safely(record.socket)
        return True

    def stop(self) -> None:
        """Gracefully shut down the server and close all active sockets."""
        if self._shutdown_event.is_set() and self._server_socket is None:
            return

        self.logger.info("Shutting down NetBridge TCP Server...")
        self._shutdown_event.set()

        self._close_socket_safely(self._server_socket)
        self._server_socket = None

        with self._clients_lock:
            active_records = list(self._connected_clients.values())

        for record in active_records:
            self._close_socket_safely(record.socket)

        if self._accept_thread is not None and self._accept_thread.is_alive():
            self._accept_thread.join(timeout=ACCEPT_TIMEOUT + 1.0)
            self._accept_thread = None

        self.logger.info("NetBridge TCP Server stopped cleanly.")

    @staticmethod
    def _close_socket_safely(sock: Optional[socket.socket]) -> None:
        """Shutdown and close a socket without raising errors if already closed."""
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    server = NetBridgeServer()
    try:
        server.start(blocking=False)
        print(f"Server running on port {server.port}. Press Ctrl+C to stop.")
        while server.is_running:
            threading.Event().wait(1.0)
    except KeyboardInterrupt:
        print("\nInterrupt received, stopping server...")
    finally:
        server.stop()
