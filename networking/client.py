"""NetBridge TCP Client implementation for persistent LAN connections."""

import socket
import threading
from typing import Callable, Optional

from config.settings import CLIENT_TIMEOUT, DEFAULT_PORT
from utils.logger import get_logger
from utils.network_utils import validate_ipv4, validate_port


def create_tcp_connection(host: str, port: int, timeout: float = 5.0) -> socket.socket:
    """Validate endpoint, create an IPv4 TCP socket, and connect to the server."""
    if not validate_ipv4(host):
        raise ValueError(f"Invalid IPv4 address: {host}")
    if not validate_port(port):
        raise ValueError(f"Invalid TCP port: {port}. Must be between 1 and 65535.")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
    except OSError:
        close_socket_safely(sock)
        raise
    return sock


def send_all(sock: socket.socket, data: bytes) -> None:
    """Send all bytes over a connected TCP socket."""
    if not data:
        return
    sock.sendall(data)


def recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """Read exactly num_bytes from a TCP socket or raise ConnectionError on EOF."""
    if num_bytes < 0:
        raise ValueError(f"num_bytes must be non-negative, got {num_bytes}")
    if num_bytes == 0:
        return b""

    chunks: list[bytes] = []
    remaining = num_bytes
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ConnectionError("Connection closed by peer before expected bytes were received.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def close_socket_safely(sock: Optional[socket.socket]) -> None:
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


class NetBridgeClient:
    """Persistent TCP client with thread-safe sending and background receiving."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        connect_timeout: float = 5.0,
        recv_poll_timeout: float = 1.0,
        idle_timeout: float = CLIENT_TIMEOUT,
        buffer_size: int = 4096,
        on_data_received: Optional[Callable[[bytes], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None:
        if not validate_ipv4(host):
            raise ValueError(f"Invalid IPv4 address: {host}")
        if not validate_port(port):
            raise ValueError(f"Invalid TCP port: {port}. Must be between 1 and 65535.")

        self.host = host
        self.port = port
        self.connect_timeout = connect_timeout
        self.recv_poll_timeout = recv_poll_timeout
        self.idle_timeout = idle_timeout
        self.buffer_size = buffer_size
        self.on_data_received = on_data_received
        self.on_disconnect = on_disconnect

        self.logger = get_logger("netbridge.client")
        self._socket: Optional[socket.socket] = None
        self._recv_thread: Optional[threading.Thread] = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._disconnect_event = threading.Event()

    @property
    def is_connected(self) -> bool:
        """Return True if the client holds an active TCP connection."""
        with self._state_lock:
            return self._socket is not None and not self._disconnect_event.is_set()

    def connect(self, start_receiver: bool = True) -> None:
        """Establish a persistent TCP connection to the configured server."""
        with self._state_lock:
            if self._socket is not None and not self._disconnect_event.is_set():
                self.logger.warning("Already connected to %s:%d", self.host, self.port)
                return

            self._disconnect_event.clear()
            try:
                sock = create_tcp_connection(self.host, self.port, timeout=self.connect_timeout)
                sock.settimeout(self.recv_poll_timeout)
                self._socket = sock
            except socket.timeout as exc:
                self.logger.error(
                    "Connection to %s:%d timed out after %.1fs.",
                    self.host,
                    self.port,
                    self.connect_timeout,
                )
                raise TimeoutError(f"Timed out connecting to {self.host}:{self.port}") from exc
            except OSError as exc:
                self.logger.error("Failed to connect to %s:%d: %s", self.host, self.port, exc)
                raise

        self.logger.info("Connected to NetBridge server at %s:%d", self.host, self.port)

        if start_receiver:
            self.start_receiving()

    def start_receiving(self) -> None:
        """Start the background daemon thread that listens for incoming server data."""
        with self._state_lock:
            if self._socket is None or self._disconnect_event.is_set():
                raise RuntimeError("Cannot start receiver: client is not connected.")
            if self._recv_thread is not None and self._recv_thread.is_alive():
                return

            self._recv_thread = threading.Thread(
                target=self._receive_loop,
                name="ClientRecvThread",
                daemon=True,
            )
            self._recv_thread.start()

    def send_data(self, data: bytes) -> None:
        """Send raw bytes to the server in a thread-safe manner."""
        if not data:
            return

        with self._state_lock:
            sock = self._socket
        if sock is None or self._disconnect_event.is_set():
            raise ConnectionError("Cannot send data: client is not connected.")

        with self._send_lock:
            try:
                send_all(sock, data)
                self.logger.debug("Sent %d bytes to %s:%d", len(data), self.host, self.port)
            except (BrokenPipeError, ConnectionResetError, OSError) as exc:
                self.logger.error("Send failed to %s:%d: %s", self.host, self.port, exc)
                self._handle_unexpected_disconnect(f"Send error: {exc}")
                raise ConnectionError(f"Failed to send data: {exc}") from exc

    def receive_data(self, buffer_size: Optional[int] = None) -> bytes:
        """Synchronously receive up to buffer_size bytes (for non-threaded usage)."""
        with self._state_lock:
            sock = self._socket
        if sock is None or self._disconnect_event.is_set():
            raise ConnectionError("Cannot receive data: client is not connected.")

        size = buffer_size if buffer_size is not None else self.buffer_size
        return sock.recv(size)

    def _receive_loop(self) -> None:
        """Background thread loop that receives server data and detects disconnects."""
        disconnect_reason = "Client disconnected"
        unexpected = False

        while not self._disconnect_event.is_set():
            with self._state_lock:
                sock = self._socket
            if sock is None:
                break

            try:
                data = sock.recv(self.buffer_size)
            except socket.timeout:
                # Periodic wakeup so we can check _disconnect_event
                continue
            except (ConnectionResetError, BrokenPipeError) as exc:
                disconnect_reason = f"Server connection reset: {exc}"
                unexpected = not self._disconnect_event.is_set()
                if unexpected:
                    self.logger.warning(disconnect_reason)
                break
            except OSError as exc:
                if self._disconnect_event.is_set():
                    break
                disconnect_reason = f"Socket receive error: {exc}"
                unexpected = True
                self.logger.error(disconnect_reason)
                break
            except Exception as exc:
                disconnect_reason = f"Unexpected receive error: {exc}"
                unexpected = True
                self.logger.exception(disconnect_reason)
                break

            if not data:
                disconnect_reason = "Server closed the connection (EOF)"
                unexpected = not self._disconnect_event.is_set()
                if unexpected:
                    self.logger.info(disconnect_reason)
                break

            self.logger.info("Received %d bytes from %s:%d", len(data), self.host, self.port)
            if self.on_data_received is not None:
                try:
                    self.on_data_received(data)
                except Exception as exc:
                    self.logger.exception("Error in on_data_received callback: %s", exc)

        if unexpected:
            self._handle_unexpected_disconnect(disconnect_reason)

    def _handle_unexpected_disconnect(self, reason: str) -> None:
        """Clean up socket state and notify callback after an unexpected disconnect."""
        with self._state_lock:
            if self._disconnect_event.is_set() and self._socket is None:
                return
            self._disconnect_event.set()
            sock = self._socket
            self._socket = None

        close_socket_safely(sock)
        if self.on_disconnect is not None:
            try:
                self.on_disconnect(reason)
            except Exception as exc:
                self.logger.exception("Error in on_disconnect callback: %s", exc)

    def disconnect(self) -> None:
        """Gracefully close the TCP connection and stop the background receiver."""
        with self._state_lock:
            if self._socket is None and self._disconnect_event.is_set():
                return
            self.logger.info("Disconnecting from %s:%d...", self.host, self.port)
            self._disconnect_event.set()
            sock = self._socket
            self._socket = None
            recv_thread = self._recv_thread

        close_socket_safely(sock)

        if (
            recv_thread is not None
            and recv_thread.is_alive()
            and threading.current_thread() is not recv_thread
        ):
            recv_thread.join(timeout=self.recv_poll_timeout + 1.0)

        with self._state_lock:
            self._recv_thread = None

        self.logger.info("Disconnected cleanly.")


if __name__ == "__main__":
    import time

    def _on_msg(payload: bytes) -> None:
        print(f"\n[Server -> Client] {payload!r}\n> ", end="", flush=True)

    def _on_drop(reason: str) -> None:
        print(f"\n[Disconnected] {reason}")

    target_ip = input("Server IPv4 [127.0.0.1]: ").strip() or "127.0.0.1"
    port_str = input(f"Server Port [{DEFAULT_PORT}]: ").strip()
    target_port = int(port_str) if port_str else DEFAULT_PORT

    client = NetBridgeClient(
        host=target_ip,
        port=target_port,
        on_data_received=_on_msg,
        on_disconnect=_on_drop,
    )

    try:
        client.connect(start_receiver=True)
        print("Connected! Type messages to send, or 'quit' to disconnect.")
        while client.is_connected:
            msg = input("> ")
            if msg.lower() in {"quit", "exit"}:
                break
            if msg:
                client.send_data(msg.encode("utf-8"))
                time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
    finally:
        client.disconnect()
