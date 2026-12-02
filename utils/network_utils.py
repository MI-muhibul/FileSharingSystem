"""Network utility helpers for LAN IP discovery and endpoint validation."""

import ipaddress
import socket


def get_local_lan_ip() -> str:
    """Return the active LAN IPv4 address of this machine without sending traffic."""
    temp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not transmit packets; asks the OS which interface routes to the LAN/internet.
        temp_sock.connect(("8.8.8.8", 80))
        return temp_sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        temp_sock.close()


def validate_port(port: int) -> bool:
    """Check whether port is within the valid TCP user/ephemeral range."""
    return isinstance(port, int) and 1 <= port <= 65535


def validate_ipv4(ip: str) -> bool:
    """Return True if the given string is a valid IPv4 address."""
    try:
        ipaddress.IPv4Address(ip)
        return True
    except ValueError:
        return False
