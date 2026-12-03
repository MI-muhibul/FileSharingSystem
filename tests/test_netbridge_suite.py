"""Comprehensive 15-scenario integration and unit test suite for NetBridge."""

from contextlib import closing
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest

from database.db_manager import DatabaseManager
from gui.main_window import NetBridgeApp
from networking.client import NetBridgeClient, close_socket_safely, create_tcp_connection
from networking.protocol import (
    FrameType,
    HEADER_STRUCT,
    FrameTooLargeError,
    MalformedMessageError,
    MessageType,
    UnknownFrameTypeError,
    encode_frame,
    receive_frame,
    send_binary_chunk,
    send_control_message,
)
from networking.server import NetBridgeServer
from transfer import TransferError, TransferStatus
from transfer.manager import TransferManager
from transfer.sender import FileSender
from transfer.stats import TransferStats


class TestNetBridgeComprehensive(unittest.TestCase):
    """Covers all 15 NetBridge networking, transfer, security, DB, and GUI scenarios."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.dl_dir = self.tmp_path / "downloads"
        self.db_path = self.tmp_path / "test_history.db"
        self.db = DatabaseManager(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _free_port(self) -> int:
        with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def test_01_successful_connection(self) -> None:
        port = self._free_port()
        srv = NetBridgeServer(host="127.0.0.1", port=port, client_timeout=5.0)
        srv.start(blocking=False)
        cli = NetBridgeClient(host="127.0.0.1", port=port, recv_poll_timeout=0.2)
        try:
            cli.connect(start_receiver=True)
            time.sleep(0.1)
            self.assertTrue(cli.is_connected)
            self.assertEqual(srv.get_client_count(), 1)
        finally:
            cli.disconnect()
            srv.stop()

    def test_02_failed_connection(self) -> None:
        port = self._free_port()
        cli = NetBridgeClient(host="127.0.0.1", port=port, connect_timeout=1.0)
        with self.assertRaises((OSError, TimeoutError)):
            cli.connect(start_receiver=False)
        self.assertFalse(cli.is_connected)

    def test_03_invalid_ip_address(self) -> None:
        with self.assertRaises(ValueError):
            NetBridgeClient(host="999.999.1.1", port=5001)
        with self.assertRaises(ValueError):
            create_tcp_connection("not-an-ip", 5001)

    def test_04_invalid_port(self) -> None:
        with self.assertRaises(ValueError):
            NetBridgeServer(port=0)
        with self.assertRaises(ValueError):
            NetBridgeServer(port=70000)
        with self.assertRaises(ValueError):
            NetBridgeClient(host="127.0.0.1", port=-1)

    def test_05_multiple_simultaneous_clients(self) -> None:
        port = self._free_port()
        srv = NetBridgeServer(host="127.0.0.1", port=port, max_clients=10, client_timeout=5.0)
        srv.start(blocking=False)
        clients = [NetBridgeClient(host="127.0.0.1", port=port, recv_poll_timeout=0.2) for _ in range(4)]
        try:
            for c in clients:
                c.connect(start_receiver=True)
            time.sleep(0.15)
            self.assertEqual(srv.get_client_count(), 4)
        finally:
            for c in clients:
                c.disconnect()
            time.sleep(0.15)
            self.assertEqual(srv.get_client_count(), 0)
            srv.stop()

    def test_06_small_file_transfer(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            src = self.tmp_path / "small.txt"
            src.write_bytes(b"Hello NetBridge small file!" * 4)
            sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
            res = FileSender().send_file(sock, src)
            close_socket_safely(sock)
            time.sleep(0.1)

            self.assertEqual(res.verification_status, "SUCCESS")
            self.assertEqual((self.dl_dir / "small.txt").read_bytes(), src.read_bytes())
            self.assertEqual(self.db.get_history()[0]["verification_result"], "SUCCESS")
        finally:
            srv.stop()

    def test_07_large_file_transfer(self) -> None:
        port = self._free_port()
        stats_list: list[TransferStats] = []
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            src = self.tmp_path / "large_5mb.bin"
            payload = os.urandom(5 * 1024 * 1024)
            src.write_bytes(payload)

            sock = create_tcp_connection("127.0.0.1", port, timeout=5.0)
            res = FileSender(on_stats=stats_list.append).send_file(sock, src)
            close_socket_safely(sock)
            time.sleep(0.15)

            self.assertEqual(res.verification_status, "SUCCESS")
            self.assertEqual((self.dl_dir / "large_5mb.bin").read_bytes(), payload)
            self.assertEqual(stats_list[-1].status, TransferStatus.COMPLETED)
            self.assertEqual(stats_list[-1].percentage, 100.0)
        finally:
            srv.stop()

    def test_08_zero_byte_file(self) -> None:
        port = self._free_port()
        stats_list: list[TransferStats] = []
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            src = self.tmp_path / "empty.bin"
            src.write_bytes(b"")
            sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
            res = FileSender(on_stats=stats_list.append).send_file(sock, src)
            close_socket_safely(sock)
            time.sleep(0.1)

            self.assertEqual(res.file_size, 0)
            self.assertEqual((self.dl_dir / "empty.bin").read_bytes(), b"")
            self.assertEqual(stats_list[-1].percentage, 100.0)
            self.assertEqual(stats_list[-1].eta_seconds, 0.0)
        finally:
            srv.stop()

    def test_09_duplicate_filename(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            src = self.tmp_path / "dup.bin"
            src.write_bytes(b"duplicate-test-data")
            for _ in range(2):
                sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
                FileSender().send_file(sock, src)
                close_socket_safely(sock)
            time.sleep(0.1)

            self.assertTrue((self.dl_dir / "dup.bin").exists())
            self.assertTrue((self.dl_dir / "dup (1).bin").exists())
        finally:
            srv.stop()

    def test_10_client_disconnection_during_transfer(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
            send_control_message(sock, MessageType.FILE_OFFER, {
                "transfer_id": "tx-drop-10",
                "filename": "partial.bin",
                "file_size": 50_000,
                "sha256": "a" * 64,
            })
            self.assertEqual(receive_frame(sock).control.type, MessageType.FILE_ACCEPT)
            send_control_message(sock, MessageType.FILE_START, {"transfer_id": "tx-drop-10", "chunk_size": 1024})
            send_binary_chunk(sock, b"x" * 1024)
            sock.close()
            time.sleep(0.15)

            self.assertEqual(manager.get_transfer_state("tx-drop-10")["status"], "FAILED")
            self.assertFalse((self.dl_dir / "partial.bin").exists())
            self.assertFalse((self.dl_dir / "partial.bin.part").exists())
        finally:
            srv.stop()

    def test_11_server_shutdown_during_transfer(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
        try:
            send_control_message(sock, MessageType.FILE_OFFER, {
                "transfer_id": "tx-srv-stop-11",
                "filename": "interrupted.bin",
                "file_size": 200_000,
                "sha256": "b" * 64,
            })
            self.assertEqual(receive_frame(sock).control.type, MessageType.FILE_ACCEPT)
            send_control_message(sock, MessageType.FILE_START, {"transfer_id": "tx-srv-stop-11", "chunk_size": 1024})
            send_binary_chunk(sock, b"z" * 1024)
            srv.stop()
            time.sleep(0.15)
            with self.assertRaises((ConnectionError, OSError)):
                receive_frame(sock)
            self.assertFalse((self.dl_dir / "interrupted.bin").exists())
            self.assertFalse((self.dl_dir / "interrupted.bin.part").exists())
        finally:
            close_socket_safely(sock)

    def test_12_file_integrity_failure(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
            bad_sha = "0" * 64
            send_control_message(sock, MessageType.FILE_OFFER, {
                "transfer_id": "tx-bad-hash-12",
                "filename": "bad_hash.bin",
                "file_size": 1024,
                "sha256": bad_sha,
            })
            self.assertEqual(receive_frame(sock).control.type, MessageType.FILE_ACCEPT)
            send_control_message(sock, MessageType.FILE_START, {"transfer_id": "tx-bad-hash-12", "chunk_size": 1024})
            send_binary_chunk(sock, b"corrupt" * 128 + b"x" * 128)
            send_control_message(sock, MessageType.FILE_COMPLETE, {
                "transfer_id": "tx-bad-hash-12",
                "total_bytes": 1024,
                "sha256": bad_sha,
            })
            vframe = receive_frame(sock)
            close_socket_safely(sock)
            time.sleep(0.1)

            self.assertEqual(vframe.control.type, MessageType.VERIFY_RESULT)
            self.assertEqual(vframe.control.payload["status"], "FAILED")
            self.assertFalse((self.dl_dir / "bad_hash.bin").exists())
            self.assertEqual(self.db.get_history()[0]["verification_result"], "FAILED")
        finally:
            srv.stop()

    def test_13_invalid_protocol_messages(self) -> None:
        s1, s2 = socket.socketpair()
        try:
            s1.sendall(encode_frame(FrameType.CONTROL, b"{invalid-json"))
            with self.assertRaises(MalformedMessageError):
                receive_frame(s2)
        finally:
            s1.close(); s2.close()

        s3, s4 = socket.socketpair()
        try:
            s3.sendall(HEADER_STRUCT.pack(4, 0x99))
            with self.assertRaises(UnknownFrameTypeError):
                receive_frame(s4)
        finally:
            s3.close(); s4.close()

        s5, s6 = socket.socketpair()
        try:
            s5.sendall(HEADER_STRUCT.pack(99_999_999, FrameType.CONTROL))
            with self.assertRaises(FrameTooLargeError):
                receive_frame(s6)
        finally:
            s5.close(); s6.close()

    def test_14_gui_responsiveness_during_transfer(self) -> None:
        port = self._free_port()
        src = self.tmp_path / "ui_1mb.bin"
        src.write_bytes(os.urandom(1024 * 1024))

        app = NetBridgeApp(port=port, download_dir=self.dl_dir, db_path=self.db_path, auto_start_server=True)
        try:
            cv = app._connect_view
            cv._ip_entry.delete(0, "end")
            cv._ip_entry.insert(0, "127.0.0.1")
            cv._port_entry.delete(0, "end")
            cv._port_entry.insert(0, str(port))
            cv.connect_clicked()

            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                app.update()
                time.sleep(0.02)

            app._send_view.add_files([src])
            app._send_view.send_queued_files()

            ticks = 0
            max_frame_gap = 0.0
            last = time.monotonic()
            deadline = last + 2.0
            while time.monotonic() < deadline:
                now = time.monotonic()
                max_frame_gap = max(max_frame_gap, now - last)
                last = now
                app.update()
                ticks += 1
                time.sleep(0.01)

            self.assertGreater(ticks, 50)
            self.assertLess(max_frame_gap, 0.5)
            self.assertTrue((self.dl_dir / "ui_1mb.bin").exists())
        finally:
            app._on_close()

    def test_15_concurrent_transfer_handling(self) -> None:
        port = self._free_port()
        manager = TransferManager(download_dir=self.dl_dir, db_manager=self.db)
        srv = NetBridgeServer(host="127.0.0.1", port=port, on_client_session=manager.handle_client_session)
        srv.start(blocking=False)
        try:
            files = []
            for i in range(3):
                p = self.tmp_path / f"src_{i}" / "concurrent.bin"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(os.urandom(120_000))
                files.append(p)

            errors = []
            def upload(idx: int) -> None:
                sock = create_tcp_connection("127.0.0.1", port, timeout=3.0)
                try:
                    FileSender(chunk_size=16384).send_file(sock, files[idx])
                except Exception as exc:
                    errors.append(exc)
                finally:
                    close_socket_safely(sock)

            threads = [threading.Thread(target=upload, args=(i,)) for i in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10.0)
            time.sleep(0.15)

            self.assertEqual(errors, [])
            saved = sorted(p.name for p in self.dl_dir.iterdir())
            self.assertEqual(saved, ["concurrent (1).bin", "concurrent (2).bin", "concurrent.bin"])
            self.assertEqual(len(self.db.get_history(verification_result="SUCCESS")), 3)
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
