"""Centralized configuration settings for NetBridge."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Networking settings
DEFAULT_HOST = "0.0.0.0"  # Bind to all interfaces to allow LAN connections
DEFAULT_PORT = 5001
LISTEN_BACKLOG = 5
ACCEPT_TIMEOUT = 1.0      # Seconds before accept() wakes up to check shutdown
CLIENT_TIMEOUT = 30.0     # Seconds before an idle client recv() times out
MAX_CLIENTS = 10

# Transfer & protocol settings
CHUNK_SIZE = 65536              # 64 KB chunks for streaming
MAX_HEADER_SIZE = 1048576       # 1 MB cap for JSON control messages
MAX_FILE_SIZE = 1073741824      # 1 GB default maximum file size limit
MAX_ACTIVE_TRANSFERS = 10       # Cap simultaneous active transfers to prevent exhaustion
AUTH_TOKEN = None               # Optional shared secret string for peer authentication

# Storage & logging paths
DOWNLOAD_DIR = BASE_DIR / "downloads"
LOG_DIR = BASE_DIR / "logs"
DB_PATH = BASE_DIR / "netbridge_history.db"
