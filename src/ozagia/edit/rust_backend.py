"""Explicit opt-in facade for the versioned Rust lossless-text extension.

Nothing in :mod:`ozagia.edit.lossless` imports this module. Callers must opt in
directly after the optional `ozagia_edit_v1` wheel is installed.
"""
from __future__ import annotations

from importlib import import_module
from typing import Iterable

from ozagia.edit.lossless import Leaf, LosslessError, LosslessText

_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1
_EXTENSION_NAME = "ozagia_edit_v1"
_EXTENSION_API_VERSION = 1


def _has_surrogate(value: str) -> bool:
    return any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def _extension():
    try:
        module = import_module(_EXTENSION_NAME)
    except ImportError as exc:
        raise RuntimeError(
            "the opt-in Rust edit backend is unavailable; install its platform wheel"
        ) from exc
    version = getattr(module, "api_version", lambda: None)()
    if version != _EXTENSION_API_VERSION:
        raise RuntimeError(
            f"unsupported Rust edit backend API version {version!r}; "
            f"expected {_EXTENSION_API_VERSION}"
        )
    return module


class RustLosslessText:
    """LosslessText-compatible opt-in wrapper with deterministic Python fallback.

    The existing Python class remains the default and is never switched by this
    module. Values outside Rust's string/index representation use the Python
    implementation before the operation begins.
    """

    def __init__(self, leaves: Iterable[Leaf], source: str | None = None):
        self.leaves = list(leaves)
        self._rust = _extension()
        self._python: LosslessText | None = None
        if not self._representable(source):
            self._switch_to_python()
        self._source = source if source is not None else self.render()
        if source is not None and self.render() != source:
            raise LosslessError("leaf structure does not round-trip the source")

    @classmethod
    def from_lines(cls, source: str) -> "RustLosslessText":
        instance = cls.__new__(cls)
        instance._rust = _extension()
        instance._python = None
        instance.leaves = []
        if type(source) is str and not _has_surrogate(source):
            instance.leaves = [Leaf(kind, text) for kind, text in instance._rust.from_lines(source)]
        else:
            instance._python = LosslessText.from_lines(source)
            instance.leaves = instance._python.leaves
        instance._source = source
        return instance

    @classmethod
    def from_python(cls, source: str) -> "RustLosslessText":
        python_document = LosslessText.from_python(source)
        return cls(python_document.leaves, source)

    def _representable(self, source: str | None = None) -> bool:
        if source is not None and (type(source) is not str or _has_surrogate(source)):
            return False
        return all(
            type(leaf.kind) is str
            and type(leaf.text) is str
            and not _has_surrogate(leaf.kind)
            and not _has_surrogate(leaf.text)
            for leaf in self.leaves
        )

    def _switch_to_python(self) -> LosslessText:
        if self._python is None:
            self._python = LosslessText(self.leaves)
            self.leaves = self._python.leaves
        return self._python

    def _leaf_tuples(self) -> list[tuple[str, str]]:
        return [(leaf.kind, leaf.text) for leaf in self.leaves]

    def render(self) -> str:
        if self._python is not None or not self._representable():
            return self._switch_to_python().render()
        return self._rust.render(self._leaf_tuples())

    def __len__(self) -> int:
        if self._python is not None or not self._representable():
            return len(self._switch_to_python())
        return self._rust.text_len(self._leaf_tuples())

    def _run_python(self, method: str, *args) -> None:
        document = self._switch_to_python()
        getattr(document, method)(*args)
        self.leaves = document.leaves
        self._source = document._source

    def replace(self, start: int, end: int, text: str) -> None:
        can_use_rust = (
            self._python is None
            and self._representable()
            and type(start) is int
            and type(end) is int
            and _I64_MIN <= start <= _I64_MAX
            and _I64_MIN <= end <= _I64_MAX
            and type(text) is str
            and not _has_surrogate(text)
        )
        if not can_use_rust:
            self._run_python("replace", start, end, text)
            return
        try:
            leaves = self._rust.replace(self._leaf_tuples(), start, end, text)
        except ValueError as exc:
            raise LosslessError(str(exc)) from exc
        self.leaves = [Leaf(kind, value) for kind, value in leaves]
        self._source = self.render()

    def insert(self, at: int, text: str) -> None:
        self.replace(at, at, text)

    def delete(self, start: int, end: int) -> None:
        self.replace(start, end, "")

    def cst_records(self) -> list[dict[str, object]]:
        if self._python is not None or not self._representable():
            return self._switch_to_python().cst_records()
        return [
            {
                "kind": kind,
                "text": text,
                "start": start,
                "end": end,
                "child_index": child_index,
            }
            for kind, text, start, end, child_index in self._rust.cst_records(
                self._leaf_tuples()
            )
        ]

    def stats(self) -> dict[str, int]:
        if self._python is not None or not self._representable():
            return self._switch_to_python().stats()
        return dict(self._rust.stats(self._leaf_tuples()))
