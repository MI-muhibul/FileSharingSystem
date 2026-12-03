# NetBridge – Smart LAN File Sharing System
## Computer Networking Lab – Final Project Documentation

---

## 1. Project Introduction
**NetBridge** is a cross-platform desktop LAN file-sharing application built with **Python 3**, raw **TCP sockets (`AF_INET`, `SOCK_STREAM`)**, **CustomTkinter**, and **SQLite**. It enables multiple devices on the same Local Area Network (Wi-Fi or Ethernet) to establish persistent TCP connections, transfer files of arbitrary size in binary chunks, verify end-to-end file integrity using **SHA-256**, monitor real-time transfer statistics, and audit transfer history.

---

## 2. Problem Statement
Sharing files across laptops on a local network often relies on:
* Cloud drives or messaging apps that waste internet bandwidth and upload private files to external servers.
* OS-specific sharing protocols (e.g., SMB/AirDrop) that fail across heterogeneous systems or restrictive firewall profiles.
* Naive socket scripts that load entire files into RAM, confuse control commands with raw file bytes on TCP streams, freeze the GUI during transfers, or silently save corrupted/partial files.

NetBridge solves these problems with a clean, framed TCP application protocol, chunked streaming, cryptographic integrity verification, and a non-blocking desktop interface.

---

## 3. Objectives
1. Implement a multithreaded TCP client-server architecture for LAN communication.
2. Design a binary-safe **Type-Length-Value (TLV)** framing protocol separating JSON control messages from raw binary file chunks.
3. Stream files in fixed `64 KB` (`65536`-byte) chunks without loading entire files into memory.
4. Guarantee file integrity using incremental **SHA-256** hashing and atomic `.part` promotion.
5. Provide real-time transfer statistics (percentage, current/average speed, ETA, status).
6. Persist transfer history, metadata, devices, and verification outcomes in **SQLite**.
7. Deliver a responsive, Dark/Light themed **CustomTkinter** GUI that never blocks on network I/O.

---

## 4. Functional Requirements
* **Server Management**: Start/stop `NetBridgeServer` on `0.0.0.0:5001`, display local LAN IPv4, accept up to `10` concurrent clients, and disconnect individual peers.
* **Client Connection**: Validate target IPv4/port, connect/disconnect/reconnect in background threads, and detect unexpected server drops.
* **File Transfer**: Select local files via file dialog, select a connected receiver, stream binary chunks, prevent overwriting duplicate filenames (`name (1).ext`), and support mid-transfer cancellation.
* **Integrity Verification**: Compute SHA-256 on sender and receiver, exchange `VERIFY_RESULT` (`SUCCESS` / `FAILED`), and delete corrupted `.part` files.
* **Monitoring & History**: Display live progress bars, speed, and ETA on **Active Transfers**, and search/filter past transfers in **Transfer History**.

---

## 5. Non-Functional Requirements
* **Reliability**: Exact-byte framing (`recv_exact`) handles TCP fragmentation and coalescing; incomplete transfers clean up `.part` files deterministically.
* **Concurrency & Responsiveness**: Per-client daemon worker threads (`ClientWorker-<id>`) and `queue.Queue` + Tkinter `after(50, ...)` polling with per-tick update coalescing.
* **Security**: Filename sanitization, directory traversal prevention (`ensure_within_directory`), `MAX_HEADER_SIZE` (`1 MB`), `MAX_FILE_SIZE` (`1 GB`), `CLIENT_TIMEOUT` (`30.0s`), optional IP allowlist, and optional `AUTH_TOKEN`.
* **Maintainability**: Strict separation of `config/`, `networking/`, `transfer/`, `database/`, `gui/`, `utils/`, and `tests/`.

---

## 6. System Architecture

```mermaid
flowchart TB
    subgraph GUI["GUI Layer (CustomTkinter - Main Thread)"]
        Main["NetBridgeApp (gui/main_window.py)"]
        Views["8 Views: Dashboard, Connect, Devices, Send, Receive, Active, History, Settings"]
    end

    subgraph Core["Networking & Transfer Engine (Background Threads)"]
        Srv["NetBridgeServer (networking/server.py)"]
        Cli["NetBridgeClient (networking/client.py)"]
        Proto["TLV + JSON Protocol (networking/protocol.py)"]
        Mgr["TransferManager (transfer/manager.py)"]
        Xfer["FileSender / FileReceiver / Stats / SHA-256"]
    end

    subgraph Storage["Persistence & OS"]
        DB["DatabaseManager (SQLite - netbridge_history.db)"]
        FS["DOWNLOAD_DIR (downloads/) & logs/netbridge.log"]
    end

    Main <-->|"queue.Queue + after()"| Core
    Views --> Main
    Srv --> Mgr
    Cli --> Proto
    Mgr --> Xfer
    Xfer --> Proto
    Mgr --> DB
    Xfer --> FS
```

---

## 7. TCP Networking Implementation
* **Server** ([networking/server.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/networking/server.py)): Uses `socket(AF_INET, SOCK_STREAM)` with `SO_REUSEADDR = 1`, `ACCEPT_TIMEOUT = 1.0s`, `LISTEN_BACKLOG = 5`, and `CLIENT_TIMEOUT = 30.0s`. `ServerAcceptThread` accepts connections without blocking shutdown and spawns `ClientWorker-<client_id>` threads. Connected peers are tracked in `_connected_clients` under `_clients_lock`.
* **Client** ([networking/client.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/networking/client.py)): Validates endpoints via `validate_ipv4()` and `validate_port()`, connects with `create_tcp_connection()`, sends thread-safely under `_send_lock`, and runs `ClientRecvThread` to detect data or server EOF.
* **LAN Discovery** ([utils/network_utils.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/utils/network_utils.py)): `get_local_lan_ip()` queries the OS routing table via a temporary UDP `connect(("8.8.8.8", 80))` without transmitting packets.

---

## 8. Communication Protocol
TCP is a byte stream and does not preserve message boundaries. NetBridge solves this in [networking/protocol.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/networking/protocol.py) using a **5-byte fixed header** (`struct.Struct("!IB")`):
* **Bytes `0..3`**: Unsigned 32-bit big-endian payload length (`!I`).
* **Byte `4`**: Frame type (`0x01` = JSON Control, `0x02` = Raw Binary File Chunk).
* **Control Message Types**: `CONNECT`, `CLIENT_INFO`, `FILE_OFFER`, `FILE_ACCEPT`, `FILE_REJECT`, `FILE_START`, `FILE_CHUNK`, `FILE_COMPLETE`, `VERIFY_RESULT`, `FILE_ERROR`, `DISCONNECT`.
* **Validation**: Rejects non-UTF-8, broken JSON, `NaN`/`Infinity`, missing required fields, unknown frame types, and frames exceeding `MAX_HEADER_SIZE` (`1 MB`) or `CHUNK_SIZE` (`64 KB`).

---

## 9. File Transfer Mechanism
1. **Offer & Reserve**: `FileSender` ([transfer/sender.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/transfer/sender.py)) computes file size and SHA-256, then sends `FILE_OFFER`. `FileReceiver` ([transfer/receiver.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/transfer/receiver.py)) validates size and disk space, atomically reserves `<filename>.part` via `reserve_unique_part_filepath()`, and replies `FILE_ACCEPT`.
2. **Chunked Streaming**: Sender sends `FILE_START`, streams `64 KB` blocks in `0x02` frames, and sends `FILE_COMPLETE`.
3. **Commit or Cleanup**: On verified completion, `.part` is promoted via `os.replace()`. On disconnect, cancellation, or error, `.part` is deleted in `finally`.

---

## 10. Multithreading
* **Main Thread**: Runs the CustomTkinter event loop (`mainloop()`), draining UI queues via `after(50, ...)`.
* **`ServerAcceptThread` (daemon)**: Dedicated to `accept()`.
* **`ClientWorker-<id>` (daemon)**: One per connected client; runs `TransferManager.handle_client_session()` with independent `TransferState` and `cancel_event`.
* **`GuiConnectWorker` / `GuiSendWorker-<file>` (daemon)**: Execute client connects and file uploads off the GUI thread.
* **Synchronization**: `_clients_lock` (`NetBridgeServer`), `_transfers_lock` & `_path_lock` (`TransferManager`), `_send_lock` (`NetBridgeClient`), and `_lock` (`DatabaseManager`).

---

## 11. SHA-256 Verification
Implemented in [transfer/checksum.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/transfer/checksum.py):
* Sender computes `compute_file_sha256()` in `64 KB` chunks.
* Receiver updates an incremental `hashlib.sha256()` context as each `0x02` chunk is written to `.part`.
* On `FILE_COMPLETE`, `evaluate_integrity()` uses constant-time `hmac.compare_digest()` to produce `VerificationReport(status="SUCCESS" | "FAILED")`, sends `VERIFY_RESULT` to the sender, and records the result in SQLite. Corrupted files are never promoted out of `.part`.

---

## 12. GUI Design
Built with **CustomTkinter** ([gui/main_window.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/gui/main_window.py)) featuring Dark/Light/System theme switching, responsive grid weights (`minsize(920, 620)`), and 8 screens:
1. **Dashboard** (`gui/dashboard_view.py`)
2. **Connect to Server** (`gui/connect_view.py`)
3. **Connected Devices** (`gui/devices_view.py`)
4. **Send Files** (`gui/send_view.py`)
5. **Receive Files** (`gui/receive_view.py`)
6. **Active Transfers** (`gui/active_transfers_view.py`)
7. **Transfer History** (`gui/history_view.py`)
8. **Settings** (`gui/settings_view.py`)

---

## 13. Database Design
Implemented in [database/db_manager.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/database/db_manager.py) using Python's `sqlite3` with `PRAGMA foreign_keys = ON` and parameterized `?` queries across 4 tables:
1. `connected_devices` (`device_id`, `device_name`, `ip_address`, `port`, `first_seen_at`, `last_seen_at`)
2. `transfer_history` (`id`, `transfer_id`, `filename`, `file_size`, `sender`, `receiver`, `transfer_time`, `transfer_status`, `started_at`, `completed_at`)
3. `transfer_metadata` (`transfer_id`, `chunk_size`, `total_chunks`, `filepath`, `direction`, `error_message`)
4. `integrity_verifications` (`id`, `transfer_id`, `expected_sha256`, `actual_sha256`, `verification_result`, `verified_at`)

---

## 14. Security Measures
* Filename sanitization (`sanitize_filename`) stripping `/`, `\`, null bytes, and Windows reserved names (`CON`, `NUL`, etc.).
* Directory containment (`ensure_within_directory`) blocking `..` traversal outside `DOWNLOAD_DIR`.
* Collision-free `.part` reservation preventing accidental file overwrites.
* Strict frame/header caps (`MAX_HEADER_SIZE = 1 MB`), configurable `MAX_FILE_SIZE` (`1 GB`), disk-space checks, `MAX_CLIENTS = 10`, `MAX_ACTIVE_TRANSFERS = 10`, `CLIENT_TIMEOUT = 30.0s`, optional `allowed_ips`, and optional `auth_token`.

---

## 15. Testing Results
Executed `python -m unittest tests/test_netbridge_suite.py -v` ([tests/test_netbridge_suite.py](file:///c:/Users/DUBAI%20LAPTOP%20BAZAR/OneDrive/Desktop/FileSharingSystem/tests/test_netbridge_suite.py)):
* **Result**: **15 / 15 tests passed in 8.923s (`OK`)**.
* **Scenarios Verified**: Successful connection, failed connection, invalid IP, invalid port, 4 simultaneous clients, small file transfer, 5 MB large file transfer, zero-byte file, duplicate filename, client disconnect mid-transfer, server shutdown mid-transfer, SHA-256 integrity failure, malformed protocol frames, GUI responsiveness during 1 MB upload, and 3 concurrent same-filename uploads.
* **Bugs Found & Fixed**: Coalesced queued `TransferStats` updates per `transfer_id` in `ActiveTransfersView._poll_ui_queue()`, and cached snapshots in `NetBridgeApp._refresh_all_views()` to eliminate redundant widget rebuilds.

---

## 16. Wireshark Analysis
* **Filter**: `tcp.port == 5001` (or `tcp.port == 5001 && tcp.flags.syn == 1`, `tcp.len > 0`, `tcp.flags.fin == 1`).
* **Observations**: Confirms real OS kernel 3-way handshake (`SYN`, `SYN-ACK`, `ACK`), ephemeral client source ports, `~1460`-byte MTU segmentation of `64 KB` NetBridge `0x02` chunks, `Seq`/`Ack` progression, 5-byte TLV headers (`01` control / `02` binary), and `FIN`/`ACK` teardown.

---

## 17. Limitations
1. **Unencrypted Transport**: Plain TCP does not encrypt file contents or optional `auth_token` credentials on the wire.
2. **Manual IP Entry**: Peers enter the server's LAN IPv4 manually rather than using mDNS/UDP broadcast auto-discovery.
3. **No Resume Support**: Interrupted transfers delete `.part` files and restart from byte `0`.

---

## 18. Future Improvements
1. **TLS Encryption**: Wrap server/client sockets with Python's `ssl.SSLContext` (`TLS 1.3`) for confidentiality and certificate-based peer authentication.
2. **UDP / mDNS Peer Discovery**: Automatically list available NetBridge servers on the LAN.
3. **Chunked Resume**: Persist chunk offsets to resume large interrupted transfers from the last verified offset.

---

## 19. Conclusion
NetBridge demonstrates a complete, modular, and production-structured TCP networking application in Python. By combining a strict 5-byte TLV framing protocol, chunked binary streaming, multithreaded worker isolation, streaming SHA-256 verification, SQLite persistence, and a non-blocking CustomTkinter UI, the system achieves reliable and verifiable LAN file sharing.

---

## 20. References
1. Python Software Foundation — *`socket` (Low-level networking interface)*, *`threading`*, *`hashlib`*, *`sqlite3`* Standard Library Documentation.
2. Postel, J. — *RFC 793: Transmission Control Protocol (TCP)*.
3. NIST FIPS 180-4 — *Secure Hash Standard (SHS): SHA-256*.
4. Tom Schimansky — *CustomTkinter Documentation*.
5. Wireshark Foundation — *Wireshark User's Guide & Display Filter Reference*.

---

## 10-Minute Project Presentation Outline

| Slide / Time | Topic | Key Talking Points |
| :--- | :--- | :--- |
| **1. Title & Intro (0:00–1:00)** | NetBridge Overview | Smart LAN file sharing over raw TCP; problem with cloud/unframed sockets. |
| **2. Architecture (1:00–2:30)** | Modular Layers | Separation of `gui/`, `networking/`, `transfer/`, `database/`, `config/`. |
| **3. TCP & Framing (2:30–4:30)** | TLV Protocol | Why TCP is a byte stream; 5-byte `[4B length][1B type]` header separating `0x01` JSON from `0x02` binary. |
| **4. Concurrency & Integrity (4:30–6:00)** | Threads & SHA-256 | `ServerAcceptThread` + `ClientWorker` threads; `.part` atomic promotion & `VERIFY_RESULT`. |
| **5. GUI & Database (6:00–7:00)** | CustomTkinter & SQLite | `queue.Queue` + `after()` responsiveness; 4 normalized SQLite tables. |
| **6. Live Demo & Wireshark (7:00–9:00)** | Live Transfer + Capture | Connect two peers, transfer a file, show `SHA-256 SUCCESS` and Wireshark `SYN`/`0x01`/`0x02`/`FIN`. |
| **7. Testing & Conclusion (9:00–10:00)** | 15/15 Tests & Future TLS | Summary of test suite results, plain-TCP limitation, and TLS roadmap. |

---

## Live Demonstration Script

1. **Terminal 1 (Server)**: Run `python main.py`. Point out the **Dashboard** showing `Server Online`, local LAN IPv4, and port `5001`.
2. **Wireshark**: Start capture on the active LAN/Loopback interface with filter `tcp.port == 5001`.
3. **Client Window**: Open **Connect to Server**, enter the server IPv4 and `5001`, click **Connect**. Show **Connected Devices** updating to `1 / 10`.
4. **File Transfer**: Open **Send Files**, click **Browse Files...**, select a test file, and click **Send Files**. Switch to **Active Transfers** to show real-time progress bar, speed, ETA, and `COMPLETED ✓`.
5. **Verification & History**: Open **Receive Files** (file saved in `downloads/`) and **Transfer History** (`SHA-256 SUCCESS` from SQLite).
6. **Wireshark Proof**: Switch to Wireshark and point out `[SYN]`, `[SYN, ACK]`, `[ACK]`, `0x01` JSON frames, `0x02` binary chunks, and `[FIN, ACK]` on disconnect.

---

## Possible Viva Questions & Answers

1. **Q: Why can't you just call `recv(4096)` and `json.loads()` directly on a TCP socket?**  
   **A:** TCP is a byte-stream protocol, not message-oriented. A single JSON message may arrive split across multiple `recv()` calls or coalesced with the next binary chunk. NetBridge uses a 5-byte `[4B length][1B type]` header with `recv_exact()` to reconstruct exact frame boundaries.
2. **Q: How do you prevent the GUI from freezing during a large file transfer?**  
   **A:** All socket connects and file transfers run in daemon worker threads (`GuiConnectWorker`, `GuiSendWorker`, `ClientWorker`). Workers push `TransferStats` into a thread-safe `queue.Queue`, and the Tkinter main thread drains and coalesces updates via `after(50, ...)`.
3. **Q: How do you prevent two clients uploading `report.pdf` simultaneously from corrupting each other?**  
   **A:** `reserve_unique_part_filepath()` acquires `_path_lock`, checks existing files and `.part` files, and atomically creates `report.pdf.part` and `report (1).pdf.part` using exclusive creation (`open("xb")`).
4. **Q: How does SHA-256 verification work for large files without running out of RAM?**  
   **A:** Both sender and receiver hash incrementally in `64 KB` chunks using `hashlib.sha256()`. The receiver hashes chunks as they arrive to `.part` and compares digests with `hmac.compare_digest()` before `os.replace()`.
5. **Q: Is NetBridge encrypted? How would you secure it for untrusted networks?**  
   **A:** Plain TCP does not encrypt data. For untrusted networks, we recommend wrapping the `SOCK_STREAM` sockets with Python's `ssl.SSLContext` (TLS).

---

## Team Member Contribution Breakdown (2-Person Project Template)

*(Note: If completed individually, both roles represent the work of the single developer.)*

* **Member 1 — Core Networking, Protocol & Transfer Engine**:
  * Designed and implemented `networking/server.py`, `networking/client.py`, `networking/protocol.py`, `transfer/sender.py`, `transfer/receiver.py`, `transfer/manager.py`, `transfer/checksum.py`, `transfer/stats.py`, and security controls in `utils/file_utils.py`.
* **Member 2 — Desktop GUI, SQLite Database & Testing**:
  * Designed and implemented `gui/` (`main_window.py`, `sidebar.py`, `dashboard_view.py`, `connect_view.py`, `devices_view.py`, `send_view.py`, `receive_view.py`, `active_transfers_view.py`, `history_view.py`, `settings_view.py`), `database/db_manager.py`, `tests/test_netbridge_suite.py`, and Wireshark/project documentation.
