"""Unified CleverDog Hardware Abstraction Layer (Sim / HTTP / Loopback / Serial)."""

from sdk.dog import CleverDog
from sdk.protocol import Cmd, Status, crc8, decode_frame, encode_request, encode_response

__all__ = [
    "CleverDog",
    "Cmd",
    "Status",
    "crc8",
    "encode_request",
    "encode_response",
    "decode_frame",
]
