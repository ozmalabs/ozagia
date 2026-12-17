"""Special-token spellings for the DeepSeek V4 and V4.1 prompt formats.

This is a standard-library port of ``deepseek-recipe-core``'s special-token
mapping.  Rendering keeps explicit control tokens separate from plain text so a
special-token spelling typed by a user is encoded as ordinary characters.
"""
from __future__ import annotations

from enum import Enum
from typing import Any


class SpecialToken(str, Enum):
    """A kind of DeepSeek prompt or output control token."""

    Bos = "bos"
    Eos = "eos"
    ThinkingStart = "thinking_start"
    ThinkingEnd = "thinking_end"
    System = "system"
    User = "user"
    Assistant = "assistant"
    LatestReminder = "latest_reminder"
    Dsml = "dsml"
    Image = "image"
    Ref = "ref"
    RefEnd = "ref_end"
    Box = "box"
    BoxEnd = "box_end"
    Point = "point"
    PointEnd = "point_end"
    Polygon = "polygon"
    PolygonEnd = "polygon_end"

    def default_str(self) -> str:
        """Return the default literal spelling of this token."""
        return _DEFAULT_SPELLINGS[self]


_DEFAULT_SPELLINGS: dict[SpecialToken, str] = {
    SpecialToken.Bos: "<｜begin▁of▁sentence｜>",
    SpecialToken.Eos: "<｜end▁of▁sentence｜>",
    SpecialToken.ThinkingStart: "<think>",
    SpecialToken.ThinkingEnd: "</think>",
    SpecialToken.System: "<｜System｜>",
    SpecialToken.User: "<｜User｜>",
    SpecialToken.Assistant: "<｜Assistant｜>",
    SpecialToken.LatestReminder: "<｜latest_reminder｜>",
    SpecialToken.Dsml: "｜DSML｜",
    SpecialToken.Image: "<｜image｜>",
    SpecialToken.Ref: "<｜ref｜>",
    SpecialToken.RefEnd: "<｜/ref｜>",
    SpecialToken.Box: "<｜box｜>",
    SpecialToken.BoxEnd: "<｜/box｜>",
    SpecialToken.Point: "<｜point｜>",
    SpecialToken.PointEnd: "<｜/point｜>",
    SpecialToken.Polygon: "<｜polygon｜>",
    SpecialToken.PolygonEnd: "<｜/polygon｜>",
}

IMAGE_SPECIAL_TOKEN_ID = 129264

# Mapping from Python-friendly keyword names to SpecialToken members.
TOKEN_FIELDS: dict[str, SpecialToken] = {
    "bos": SpecialToken.Bos,
    "eos": SpecialToken.Eos,
    "thinking_start": SpecialToken.ThinkingStart,
    "thinking_end": SpecialToken.ThinkingEnd,
    "system": SpecialToken.System,
    "user": SpecialToken.User,
    "assistant": SpecialToken.Assistant,
    "latest_reminder": SpecialToken.LatestReminder,
    "dsml": SpecialToken.Dsml,
    "image": SpecialToken.Image,
    "ref": SpecialToken.Ref,
    "ref_end": SpecialToken.RefEnd,
    "box": SpecialToken.Box,
    "box_end": SpecialToken.BoxEnd,
    "point": SpecialToken.Point,
    "point_end": SpecialToken.PointEnd,
    "polygon": SpecialToken.Polygon,
    "polygon_end": SpecialToken.PolygonEnd,
}


class SpecialTokens:
    """A mapping from :class:`SpecialToken` to the spelling used in prompts.

    Every keyword defaults to the token's built-in spelling, so only the
    spellings being changed need to be supplied.
    """

    __slots__ = ("_map",)

    def __init__(self, **overrides: Any) -> None:
        unknown = set(overrides) - set(TOKEN_FIELDS)
        if unknown:
            name = sorted(unknown)[0]
            raise TypeError(f"unexpected keyword argument {name!r}")
        self._map = {token: token.default_str() for token in SpecialToken}
        for key, value in overrides.items():
            if not isinstance(value, str):
                raise TypeError(f"special token {key!r} must be a string")
            self._map[TOKEN_FIELDS[key]] = value

    def token(self, token: SpecialToken) -> str:
        """Return the spelling of ``token`` in this mapping."""
        if not isinstance(token, SpecialToken):
            raise TypeError("token must be a SpecialToken")
        return self._map[token]

    # Convenience aliases for callers that treat the mapping like a dict.
    __getitem__ = token

    def __repr__(self) -> str:
        overrides = ", ".join(
            f"{key}={self._map[token]!r}"
            for key, token in TOKEN_FIELDS.items()
            if self._map[token] != token.default_str()
        )
        return f"SpecialTokens({overrides})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SpecialTokens) and self._map == other._map


DEFAULT_SPECIAL_TOKENS = SpecialTokens()


__all__ = [
    "DEFAULT_SPECIAL_TOKENS",
    "IMAGE_SPECIAL_TOKEN_ID",
    "SpecialToken",
    "SpecialTokens",
    "TOKEN_FIELDS",
]
