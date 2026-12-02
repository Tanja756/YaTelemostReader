"""Read and send messages in Yandex Telemost chats from Python."""

from __future__ import annotations

from .client import TelemostClient
from .models import Chat, Message, SendResult
from .store import Store

__version__ = "0.2.0"

__all__ = ["Chat", "Message", "SendResult", "Store", "TelemostClient", "__version__"]
