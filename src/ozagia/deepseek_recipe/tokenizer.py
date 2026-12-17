"""Pure-Python byte-level BPE tokenizer and prompt-tokenizer adapter.

The upstream project binds Hugging Face ``tokenizers`` through Rust.  Ozagia's
core is standard-library only, so this module reads the same
``tokenizer.json`` format directly for the DeepSeek byte-level BPE vocabulary.
It implements the parts needed by the prompt encoders, output decoder and
optional log-probability reports: ``from_file``, ``from_str``,
``from_pretrained``, ``encode``, ``decode``, ``id_to_token`` and
``is_special_token``.  Custom tokenizers can instead provide the
``encode_ids``/``decode_ids`` methods expected by the encodings.
"""
from __future__ import annotations

import json
import os
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Sequence


def _bytes_to_unicode() -> dict[int, str]:
    bs = (list(range(ord("!"), ord("~") + 1))
          + list(range(ord("¡"), ord("¬") + 1))
          + list(range(ord("®"), ord("ÿ") + 1)))
    cs = list(bs)
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, (chr(c) for c in cs)))


_BYTE_ENCODER = _bytes_to_unicode()
_BYTE_DECODER = {char: byte for byte, char in _BYTE_ENCODER.items()}
_ASCII_PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def _is_letter(ch: str) -> bool:
    return unicodedata.category(ch)[0] in ("L", "M")


def _is_punct_or_symbol(ch: str) -> bool:
    return unicodedata.category(ch)[0] in ("P", "S")


def _is_number(ch: str) -> bool:
    return unicodedata.category(ch)[0] == "N"


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (0x4E00 <= code <= 0x9FA5 or 0x3040 <= code <= 0x309F
            or 0x30A0 <= code <= 0x30FF)


def _split_digits(text: str) -> list[str]:
    pieces: list[str] = []
    index = 0
    while index < len(text):
        ch = text[index]
        if _is_number(ch):
            end = index + 1
            while end < len(text) and _is_number(text[end]) and end - index < 3:
                end += 1
            pieces.append(text[index:end])
            index = end
        else:
            end = index + 1
            while end < len(text) and not _is_number(text[end]):
                end += 1
            pieces.append(text[index:end])
            index = end
    return pieces


def _split_cjk(text: str) -> list[str]:
    pieces: list[str] = []
    index = 0
    while index < len(text):
        if _is_cjk(text[index]):
            end = index + 1
            while end < len(text) and _is_cjk(text[end]):
                end += 1
            pieces.append(text[index:end])
            index = end
        else:
            end = index + 1
            while end < len(text) and not _is_cjk(text[end]):
                end += 1
            pieces.append(text[index:end])
            index = end
    return pieces


def _is_ascii_punct(ch: str) -> bool:
    return ch in _ASCII_PUNCT or (ch.isascii() and not ch.isalnum() and not ch.isspace())


def _split_general(text: str) -> list[str]:
    """Approximate Hugging Face's DeepSeek pretokenizer regex."""
    pieces: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        ch = text[index]
        # A single leading space joins the next word or punctuation run.
        if ch == " " and index + 1 < length:
            nxt = text[index + 1]
            if _is_letter(nxt):
                end = index + 2
                while end < length and _is_letter(text[end]):
                    end += 1
                pieces.append(text[index:end])
                index = end
                continue
            if _is_punct_or_symbol(nxt):
                end = index + 2
                while end < length and _is_punct_or_symbol(text[end]):
                    end += 1
                while end < length and text[end] in "\r\n":
                    end += 1
                pieces.append(text[index:end])
                index = end
                continue
        if _is_ascii_punct(ch) and index + 1 < length:
            nxt = text[index + 1]
            if nxt.isascii() and nxt.isalpha():
                end = index + 2
                while end < length and text[end].isascii() and text[end].isalpha():
                    end += 1
                pieces.append(text[index:end])
                index = end
                continue
        if _is_letter(ch):
            end = index + 1
            while end < length and _is_letter(text[end]):
                end += 1
            pieces.append(text[index:end])
            index = end
            continue
        if _is_punct_or_symbol(ch):
            end = index + 1
            while end < length and _is_punct_or_symbol(text[end]):
                end += 1
            while end < length and text[end] in "\r\n":
                end += 1
            pieces.append(text[index:end])
            index = end
            continue
        if ch.isspace():
            end = index
            while end < length and text[end].isspace():
                end += 1
            run = text[index:end]
            if end < length and "\n" not in run and "\r" not in run and len(run) > 1:
                pieces.append(run[:-1])
                index = end - 1
            elif "\n" in run or "\r" in run:
                # \s*[\r\n]+ matches through the contiguous newline run.
                last_newline = max(
                    (i for i in range(index, end) if text[i] in "\r\n"),
                    default=index,
                )
                stop = last_newline + 1
                while stop < end and text[stop] in "\r\n":
                    stop += 1
                pieces.append(text[index:stop])
                index = stop
            else:
                pieces.append(run)
                index = end
            continue
        # Digits and other categories (including emoji).
        end = index + 1
        while end < length:
            nxt = text[end]
            if (_is_letter(nxt) or _is_punct_or_symbol(nxt) or _is_number(nxt)
                    or nxt.isspace()):
                break
            end += 1
        pieces.append(text[index:end])
        index = end
    return pieces


def _pretokenize(text: str) -> list[str]:
    pieces: list[str] = []
    for digit_piece in _split_digits(text):
        for cjk_piece in _split_cjk(digit_piece):
            pieces.extend(_split_general(cjk_piece))
    return [piece for piece in pieces if piece]


def _byte_level_encode(text: str) -> str:
    return "".join(_BYTE_ENCODER[byte] for byte in text.encode("utf-8"))


def _byte_level_decode_token(token: str) -> bytes | None:
    try:
        return bytes(_BYTE_DECODER[ch] for ch in token)
    except KeyError:
        return None


class Tokenizer:
    """A byte-level BPE tokenizer loaded from a Hugging Face tokenizer.json."""

    def __init__(self, document: dict[str, Any]) -> None:
        try:
            model = document["model"]
            if model.get("type") != "BPE":
                raise ValueError("only byte-level BPE tokenizers are supported")
            vocab = model["vocab"]
            merges = model.get("merges", [])
        except (KeyError, AttributeError, TypeError) as exc:
            raise RuntimeError("invalid tokenizer JSON: missing BPE model") from exc
        if not isinstance(vocab, dict) or not isinstance(merges, list):
            raise RuntimeError("invalid tokenizer JSON: malformed BPE model")
        self._vocab: dict[str, int] = {str(token): int(token_id)
                                       for token, token_id in vocab.items()}
        self._id_to_vocab: dict[int, str] = {token_id: token
                                             for token, token_id in self._vocab.items()}
        self._merges: dict[tuple[str, str], int] = {}
        for rank, merge in enumerate(merges):
            if isinstance(merge, str):
                parts = merge.split(" ")
                if len(parts) != 2:
                    raise RuntimeError("invalid tokenizer JSON: malformed merge")
                pair = (parts[0], parts[1])
            elif isinstance(merge, list) and len(merge) == 2:
                pair = (str(merge[0]), str(merge[1]))
            else:
                raise RuntimeError("invalid tokenizer JSON: malformed merge")
            self._merges[pair] = rank
        self._added: dict[str, int] = {}
        self._added_by_id: dict[int, str] = {}
        for row in document.get("added_tokens", []) or []:
            if (isinstance(row, dict) and isinstance(row.get("content"), str)
                    and isinstance(row.get("id"), int)):
                content = row["content"]
                token_id = row["id"]
                self._added[content] = token_id
                self._added_by_id[token_id] = content
                self._id_to_vocab.setdefault(token_id, content)
                self._vocab.setdefault(content, token_id)
        # Plain-text BPE encoding avoids treating an added-token spelling as
        # one special token.  Excluding those keys from the base vocabulary
        # enforces the same distinction as the Rust PromptTokenizer.
        self._base_vocab: dict[str, int] = {
            token: token_id for token, token_id in self._vocab.items()
            if token not in self._added
        }
        self._added_lengths = sorted({len(token) for token in self._added}, reverse=True)
        self._merge_cache: dict[tuple[tuple[str, ...], bool], tuple[str, ...]] = {}

    @classmethod
    def from_str(cls, text: str) -> "Tokenizer":
        if not isinstance(text, str):
            raise TypeError("tokenizer JSON must be a string")
        try:
            document = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise RuntimeError("invalid tokenizer JSON") from exc
        if not isinstance(document, dict):
            raise RuntimeError("invalid tokenizer JSON")
        return cls(document)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> "Tokenizer":
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"could not read tokenizer file: {exc}") from exc
        return cls.from_str(text)

    @classmethod
    def from_pretrained(cls, name: str, *,
                        cache_dir: str | os.PathLike[str] | None = None) -> "Tokenizer":
        """Load a tokenizer.json from a local path or the Hugging Face Hub."""
        local = Path(name)
        if local.is_file():
            return cls.from_file(local)
        directory = (Path(cache_dir) if cache_dir
                     else Path.home() / ".cache" / "ozagia" / "tokenizers")
        safe = name.replace("/", "--")
        cached = directory / safe / "tokenizer.json"
        if cached.is_file():
            return cls.from_file(cached)
        url = f"https://huggingface.co/{name}/resolve/main/tokenizer.json"
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                raw = response.read()
            text = raw.decode("utf-8")
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise RuntimeError(f"could not download tokenizer {name!r}: {exc}") from exc
        tokenizer = cls.from_str(text)
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return tokenizer

    @property
    def vocab_size(self) -> int:
        return len(self._id_to_vocab)

    def id_to_token(self, token_id: int) -> str | None:
        if token_id in self._added_by_id:
            return self._added_by_id[token_id]
        return self._id_to_vocab.get(token_id)

    def is_special_token(self, token_id: int) -> bool:
        return token_id in self._added_by_id

    def _merge(self, symbols: tuple[str, ...], *, base: bool) -> tuple[str, ...]:
        key = (symbols, base)
        cached = self._merge_cache.get(key)
        if cached is not None:
            return cached
        parts = list(symbols)
        while len(parts) > 1:
            best_rank = None
            best_index = -1
            for index in range(len(parts) - 1):
                rank = self._merges.get((parts[index], parts[index + 1]))
                if rank is not None and (best_rank is None or rank < best_rank):
                    best_rank = rank
                    best_index = index
            if best_rank is None:
                break
            merged = parts[best_index] + parts[best_index + 1]
            parts[best_index:best_index + 2] = [merged]
        result = tuple(parts)
        if len(self._merge_cache) < 8192:
            self._merge_cache[key] = result
        return result

    def _encode_bpe(self, text: str, *, base: bool) -> list[int]:
        vocab = self._base_vocab if base else self._vocab
        ids: list[int] = []
        for piece in _pretokenize(text):
            symbols = list(_byte_level_encode(piece))
            if not symbols:
                continue
            merged = self._merge(tuple(symbols), base=base)
            for token_text in merged:
                token_id = vocab.get(token_text)
                if token_id is None:
                    token_id = self._vocab.get(token_text, 0)
                ids.append(token_id)
        return ids

    def _split_added(self, text: str) -> Iterable[tuple[str, bool]]:
        index = 0
        length = len(text)
        buffer_start = 0
        while index < length:
            match = None
            for size in self._added_lengths:
                if index + size <= length:
                    candidate = text[index:index + size]
                    if candidate in self._added:
                        match = candidate
                        break
            if match is not None:
                if buffer_start < index:
                    yield text[buffer_start:index], False
                yield match, True
                index += len(match)
                buffer_start = index
            else:
                index += 1
        if buffer_start < length:
            yield text[buffer_start:], False

    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        """Encode ``text``; special/added spellings in text are recognized."""
        del add_special_tokens  # DeepSeek's tokenizer adds no BOS by default.
        ids: list[int] = []
        for segment, is_added in self._split_added(text):
            if is_added:
                ids.append(self._added[segment])
            else:
                ids.extend(self._encode_bpe(segment, base=False))
        return ids

    def decode(self, ids: Sequence[int], skip_special_tokens: bool = False) -> str:
        """Decode token IDs to text, keeping or skipping added tokens."""
        pieces: list[str] = []
        byte_buffer = bytearray()

        def flush() -> None:
            if byte_buffer:
                pieces.append(bytes(byte_buffer).decode("utf-8", errors="replace"))
                byte_buffer.clear()

        for token_id in ids:
            token_id = int(token_id)
            if token_id in self._added_by_id:
                if skip_special_tokens:
                    continue
                flush()
                pieces.append(self._added_by_id[token_id])
                continue
            token = self._id_to_vocab.get(token_id)
            if token is None:
                continue
            raw = _byte_level_decode_token(token)
            if raw is None:
                raw = token.encode("utf-8")
            byte_buffer.extend(raw)
        flush()
        return "".join(pieces)

    def encode_ids(self, text: str, special_ranges: Sequence[tuple[int, int]]) -> list[int]:
        """Encode a prompt with explicit special ranges."""
        prompt_tokenizer = PromptTokenizer(self)
        return prompt_tokenizer.encode_ids(text, special_ranges)

    def decode_ids(self, ids: Sequence[int], skip_special_tokens: bool = False) -> str:
        return self.decode(ids, skip_special_tokens)

    def count_tokens(self, text: str) -> int:
        return len(self._encode_bpe(text, base=True))


class PromptTokenizer:
    """A tokenizer prepared for prompt encoding.

    Explicit special ranges encode as the added-vocabulary token ID of their
    spelling; plain regions encode without the added vocabulary.
    """

    def __init__(self, tokenizer: Tokenizer) -> None:
        if not isinstance(tokenizer, Tokenizer):
            raise TypeError("Tokenizer must wrap a Tokenizer")
        self._tokenizer = tokenizer
        self._added = dict(tokenizer._added)

    def encode_ids(self, text: str, special_ranges: Sequence[tuple[int, int]]) -> list[int]:
        ids: list[int] = []
        start = 0
        previous_end = 0
        for range_start, range_end in special_ranges:
            if (range_start < previous_end or range_end < range_start
                    or range_end > len(text)):
                raise RuntimeError("special ranges are out of order or bounds")
            plain = text[start:range_start]
            ids.extend(self._tokenizer._encode_bpe(plain, base=True))
            spelling = text[range_start:range_end]
            token_id = self._added.get(spelling)
            if token_id is None:
                raise RuntimeError(
                    f"special token {spelling!r} is not in the added vocabulary")
            ids.append(token_id)
            start = range_end
            previous_end = range_end
        ids.extend(self._tokenizer._encode_bpe(text[start:], base=True))
        return ids


__all__ = ["PromptTokenizer", "Tokenizer"]
