"""A small, strict CBOR decoder (RFC 8949) for WebAuthn structures.

Standard library only. It reads the subset WebAuthn and COSE use: unsigned
and negative integers, byte and text strings, arrays, maps with integer or
text keys, and the simple values false, true and null. Everything else is
refused: tags, floats, indefinite lengths, reserved values, duplicate map keys,
invalid UTF-8 and nesting deeper than ``MAX_DEPTH``. Every length is checked
against the bytes that remain before anything is sliced, so a hostile header
cannot allocate more than the input already holds.
"""
from __future__ import annotations

from typing import Any

# Nesting in a WebAuthn attestation or COSE key is three or four levels deep.
MAX_DEPTH = 8
# Items in one decoded value. A 16 KiB body holds far fewer than this.
MAX_ITEMS = 1024
# The largest input accepted: the console's request body bound.
MAX_BYTES = 16_384


class CBORError(ValueError):
    """The bytes are not the CBOR subset WebAuthn uses."""


def decode(data: bytes) -> Any:
    """Decode exactly one value. Trailing bytes are an error."""
    value, end = decode_prefix(data)
    if end != len(data):
        raise CBORError("trailing bytes after the CBOR value")
    return value


def decode_prefix(data: bytes) -> tuple[Any, int]:
    """Decode the value at the start of ``data``; return it and the bytes it used."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise CBORError("CBOR input must be bytes")
    data = bytes(data)
    if len(data) > MAX_BYTES:
        raise CBORError("CBOR input exceeds its size bound")
    reader = _Reader(data)
    value = reader.item(0)
    return value, reader.pos


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.items = 0

    def _take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > len(self.data):
            raise CBORError("CBOR value is truncated")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def _argument(self, info: int) -> int:
        if info < 24:
            return info
        if info == 24:
            return int.from_bytes(self._take(1), "big")
        if info == 25:
            return int.from_bytes(self._take(2), "big")
        if info == 26:
            return int.from_bytes(self._take(4), "big")
        if info == 27:
            return int.from_bytes(self._take(8), "big")
        if info == 31:
            raise CBORError("indefinite lengths are not accepted")
        raise CBORError("reserved CBOR additional information")

    def item(self, depth: int) -> Any:
        if depth > MAX_DEPTH:
            raise CBORError("CBOR nesting is too deep")
        self.items += 1
        if self.items > MAX_ITEMS:
            raise CBORError("CBOR value has too many items")
        head = self._take(1)[0]
        major, info = head >> 5, head & 0x1F
        if major == 0:
            return self._argument(info)
        if major == 1:
            return -1 - self._argument(info)
        if major == 2:
            return self._take(self._length(info))
        if major == 3:
            try:
                return self._take(self._length(info)).decode("utf-8")
            except UnicodeDecodeError:
                raise CBORError("text string is not UTF-8") from None
        if major == 4:
            count = self._count(info)
            return [self.item(depth + 1) for _ in range(count)]
        if major == 5:
            count = self._count(info)
            result: dict[Any, Any] = {}
            for _ in range(count):
                key = self.item(depth + 1)
                if not isinstance(key, (int, str, bytes)) or isinstance(key, bool):
                    raise CBORError("map keys must be integers, text or bytes")
                if key in result:
                    raise CBORError("duplicate map key")
                result[key] = self.item(depth + 1)
            return result
        if major == 6:
            raise CBORError("CBOR tags are not accepted")
        # major 7: simple values only
        if info == 20:
            return False
        if info == 21:
            return True
        if info == 22:
            return None
        raise CBORError("unsupported CBOR simple value or float")

    def _length(self, info: int) -> int:
        length = self._argument(info)
        if length > len(self.data) - self.pos:
            raise CBORError("CBOR length exceeds the remaining input")
        return length

    def _count(self, info: int) -> int:
        count = self._argument(info)
        # Every element takes at least one byte, so a count above the remaining
        # input is malformed. This keeps the loop bounded by the input size.
        if count > len(self.data) - self.pos:
            raise CBORError("CBOR count exceeds the remaining input")
        return count


__all__ = ["CBORError", "MAX_BYTES", "MAX_DEPTH", "MAX_ITEMS", "decode", "decode_prefix"]
