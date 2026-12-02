"""Optional ANSI styling via colorama.

Colors are opt-in by TTY (``--color auto``), can be forced for screenshots
(``--color always``), and are always disabled for JSON output.
"""

from __future__ import annotations

import os
from typing import TextIO

from colorama import Back, Fore, Style, just_fix_windows_console

IMPORTANT = "[!!! ВАЖНОЕ !!!]"


def init() -> None:
    """Enable ANSI sequences in the Windows console when needed."""
    just_fix_windows_console()


def enabled(stream: TextIO, mode: str = "auto") -> bool:
    if mode == "never":
        return False
    if mode == "always":
        return True
    if "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    try:
        return bool(stream.isatty())
    except AttributeError:
        return False


def group(text: str, color: bool) -> str:
    """Group name on a blue background."""
    if not color:
        return text
    return f"{Back.BLUE}{Fore.WHITE}{Style.BRIGHT} {text} {Style.RESET_ALL}"


def date(text: str, color: bool) -> str:
    if not color:
        return text
    return f"{Fore.CYAN}{text}{Style.RESET_ALL}"


def author(text: str, color: bool) -> str:
    if not color:
        return text
    return f"{Fore.YELLOW}{text}{Style.RESET_ALL}"


def message_header(when: str, who: str, important: bool, color: bool) -> str:
    """``[date] author``; important messages get a red background and a marker."""
    if important:
        plain = f"{IMPORTANT} [{when}] {who}"
        if not color:
            return plain
        return f"{Back.RED}{Fore.WHITE}{Style.BRIGHT}{plain}{Style.RESET_ALL}"
    if not color:
        return f"[{when}] {who}"
    return f"{Fore.CYAN}[{when}]{Style.RESET_ALL} {Fore.YELLOW}{who}{Style.RESET_ALL}"
