"""Centralized color palette, typography, and spacing tokens for NetBridge GUI."""

import customtkinter as ctk

COLORS = {
    "bg_app": ("#F8FAFC", "#0F172A"),
    "bg_sidebar": ("#F1F5F9", "#111827"),
    "bg_card": ("#FFFFFF", "#1E293B"),
    "bg_subtle": ("#E2E8F0", "#334155"),
    "border": ("#CBD5E1", "#334155"),
    "text_primary": ("#0F172A", "#F8FAFC"),
    "text_secondary": ("#475569", "#94A3B8"),
    "accent_primary": ("#2563EB", "#3B82F6"),
    "accent_hover": ("#1D4ED8", "#2563EB"),
    "status_success": ("#16A34A", "#22C55E"),
    "status_warning": ("#D97706", "#F59E0B"),
    "status_danger": ("#DC2626", "#EF4444"),
}

NAV_ITEMS: list[tuple[str, str]] = [
    ("dashboard", "Dashboard"),
    ("connect", "Connect to Server"),
    ("devices", "Connected Devices"),
    ("send", "Send Files"),
    ("receive", "Receive Files"),
    ("active", "Active Transfers"),
    ("history", "Transfer History"),
    ("settings", "Settings"),
]


def make_font(size: int = 13, weight: str = "normal", mono: bool = False) -> ctk.CTkFont:
    """Create a consistent CTkFont using Segoe UI or Consolas for monospace values."""
    family = "Consolas" if mono else "Segoe UI"
    return ctk.CTkFont(family=family, size=size, weight=weight)
