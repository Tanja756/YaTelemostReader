"""Read-only access to Yandex Telemost chats from Python."""

from __future__ import annotations

from .client import TelemostClient
from .models import Chat, Message
from .store import Store

__version__ = "0.1.0"

__all__ = ["Chat", "Message", "Store", "TelemostClient", "__version__"]
