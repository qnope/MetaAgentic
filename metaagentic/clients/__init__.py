from .base import Client, ClientError
from .cli import CliClient
from .claude import ClaudeClient
from .cursor import CursorClient
from .registry import available_clients, client_class, create_client, register_client

register_client(ClaudeClient)
register_client(CursorClient)

__all__ = ["Client", "ClientError", "CliClient", "ClaudeClient", "CursorClient",
           "available_clients", "client_class", "create_client", "register_client"]
