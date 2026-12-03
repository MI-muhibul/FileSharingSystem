"""Top-level entry point to launch the NetBridge desktop application."""

from gui.main_window import NetBridgeApp


def main() -> None:
    """Instantiate and run the NetBridge CustomTkinter application."""
    app = NetBridgeApp()
    app.mainloop()


if __name__ == "__main__":
    main()
