"""Shared read/hash/write transaction for the edit adapters.

The Python, JSON, Markdown and CST edit adapters (and adapter edit engines)
use it to read a file once, bind every hash to the bytes on disk, keep the original
line endings and byte-order mark, and write atomically with a backup.

Contract:

  * `read_source` reads the exact bytes once. It strips a UTF-8 BOM, decodes
    strictly as UTF-8, and refuses other declared encodings. Line endings stay
    in the text; `detect_newline` names the file's dominant style.
  * `sha256` values are over the raw bytes on disk, BOM included.
  * `write_source` writes the bytes that were read to a backup, writes the
    edited text to a temp file in the same directory, re-reads the target just
    before replacing it, and refuses if it changed since the read.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import time
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from ozagia.config import state_path

_BOM = b"\xef\xbb\xbf"
_CODING_RE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")
_UTF8_NAMES = frozenset({"utf-8", "utf8", "utf-8-sig"})
_PY_SUFFIXES = frozenset({".py", ".pyi"})
_LONE_CR_RE = re.compile(r"\r(?!\n)")
_BACKUP_ATTEMPTS = 5


def detect_newline(text: str) -> str:
    """The dominant newline style: "\\r\\n", "\\n" or "\\r".

    Counts CRLF pairs, LFs not preceded by CR, and lone CRs. A tie, or a text
    with no newline, resolves to "\\n".
    """
    counts = {
        "\r\n": text.count("\r\n"),
        "\n": len(re.findall(r"(?<!\r)\n", text)),
        "\r": len(re.findall(r"\r(?!\n)", text)),
    }
    best = max(counts.values())
    if best == 0:
        return "\n"
    winners = [name for name, n in counts.items() if n == best]
    return winners[0] if len(winners) == 1 else "\n"


def normalize_newlines(text: str, newline: str) -> str:
    """Convert every CRLF, lone CR and lone LF in `text` to `newline`."""
    return re.sub(r"\r\n|\r|\n", lambda _m: newline, text)


#: The line breaks Codex's apply_patch and ozagia's line numbers count:
#: CRLF, lone CR and LF (the patch checker, region replies and key edits all
#: number lines with it).
LINE_BREAK_RE = re.compile(r"(\r\n|\r|\n)")


def line_starts(text: str) -> list[int]:
    """The offset of each line's first character (lines end at CRLF, lone
    CR or LF); a text ending in a line break has a last, empty entry at
    `len(text)`."""
    return [0, *(m.end() for m in LINE_BREAK_RE.finditer(text))]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def in_git_dir(path: str | os.PathLike[str]) -> bool:
    """`path` has a `.git` component at any depth: git's own metadata
    (refs, HEAD, config), which no edit may write."""
    return ".git" in Path(os.fspath(path)).parts


@dataclass(frozen=True)
class SourceFile:
    rel: str
    path: Path
    raw: bytes
    text: str
    bom: bool
    newline: str
    sha256: str
    mode: int


def _check_encoding_cookie(text: str, rel: str, error_cls: type[Exception]) -> None:
    for line in text.splitlines()[:2]:
        m = _CODING_RE.match(line)
        if not m:
            continue
        name = m.group(1).lower()
        if name not in _UTF8_NAMES:
            raise error_cls(
                f"{rel} declares encoding {m.group(1)!r}; only UTF-8 is supported")


def read_source(root: str | Path, file: str, *, suffixes: tuple[str, ...],
                max_bytes: int, error_cls: type[Exception], binary: bool = False) -> SourceFile:
    """Read one repo file as bytes, decoded text and its metadata."""
    if not str(file or "").strip():
        raise error_cls("edit script needs file")
    root_path = Path(root).resolve()
    path = (root_path / str(file).strip()).resolve()
    try:
        rel = path.relative_to(root_path).as_posix()
    except ValueError as e:
        raise error_cls("file escapes the repo root") from e
    if path.suffix.lower() not in suffixes:
        raise error_cls(
            f"{rel}: suffix {path.suffix or '<none>'!r} is not supported; "
            f"allowed: {', '.join(suffixes)}")
    if not path.is_file():
        raise error_cls(f"no such file: {file}")
    if path.stat().st_size > max_bytes:
        raise error_cls(f"file exceeds {max_bytes} bytes")

    if binary:
        from ozagia.core.bounded_read import read_bytes
        try:
            raw = read_bytes(root_path, root_path / file, max_bytes)
        except (OSError, ValueError) as exc:
            raise error_cls('cannot read binary target safely') from exc
        return SourceFile(rel,path,raw,'',False,'',sha256_bytes(raw),path.stat().st_mode)
    raw = path.read_bytes()
    bom = raw.startswith(_BOM)
    body = raw[len(_BOM):] if bom else raw
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise error_cls(
            f"{rel} is not valid UTF-8 ({exc.reason} at byte {exc.start}); "
            f"the edit layer only writes UTF-8") from exc
    # PEP 263 coding cookies only mean something for Python source. Matching
    # them in Markdown or JSON refuses files such as "# Secure coding: rules".
    if path.suffix.lower() in _PY_SUFFIXES:
        _check_encoding_cookie(text, rel, error_cls)
    if _LONE_CR_RE.search(text):
        raise error_cls(
            f"{rel} contains lone CR characters; the edit layer supports LF and "
            f"CRLF line endings only")
    return SourceFile(
        rel=rel,
        path=path,
        raw=raw,
        text=text,
        bom=bom,
        newline=detect_newline(text),
        sha256=sha256_bytes(raw),
        mode=path.stat().st_mode,
    )


def check_base(src: SourceFile, expected: Any, error_cls: type[Exception]) -> None:
    """Refuse when the script names a base hash that is not the file's hash."""
    if expected and str(expected) != src.sha256:
        raise error_cls(
            f"stale base: file sha256 is {src.sha256}, script expected {expected}")


def encode_text(src: SourceFile, new_text: str) -> bytes:
    """The bytes that would be written for `new_text`, BOM restored if present."""
    data = new_text.encode("utf-8")
    return _BOM + data if src.bom else data


def _current_bytes(path: Path) -> bytes:
    """Re-read of the target just before replace. Separate so tests can wrap it."""
    return path.read_bytes()


def write_source(root: str | Path, src: SourceFile, new_text: str, *,
                 error_cls: type[Exception]) -> str:
    return write_bytes(root,src,encode_text(src,new_text),error_cls=error_cls)


reviewed = ContextVar('reviewed',default=None)


def write_stream(root, file, source, candidate, base, digest, error_cls):
    """Publish a reviewed streaming candidate with an independently hashed backup."""
    from ozagia.core.bounded_read import open_regular
    root = Path(root).resolve()
    target = root / file
    if reviewed.get() != (file, base, digest, None) or target.resolve() != target:
        raise error_cls('stale reviewed candidate')
    directory = state_path(root, 'edits', 'backups')
    directory.mkdir(parents=True, exist_ok=True)
    if directory.resolve() != directory:
        raise error_cls('linked backup path')

    def copy(inp, out, expected):
        inp.seek(0)
        sha = hashlib.sha256()
        while chunk := inp.read(256 * 1024):
            out.write(chunk)
            sha.update(chunk)
        if sha.hexdigest() != expected:
            raise error_cls('stale source or candidate')
        out.flush()
        os.fsync(out.fileno())

    with tempfile.NamedTemporaryFile(dir=directory, prefix=base[:12], delete=False) as backup:
        copy(source, backup, base)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.ozagia_tmp', delete=False) as tmp:
        try:
            copy(candidate, tmp, digest)
            mode = os.fstat(source.fileno()).st_mode
            os.fchmod(tmp.fileno(), stat.S_IMODE(mode) & 0o777)
            with open_regular(root, target) as current:
                before = os.fstat(current.fileno())
                if hashlib.file_digest(current, 'sha256').hexdigest() != base:
                    raise error_cls('stale base during publication')
                after = target.lstat()
                if (before.st_dev, before.st_ino, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_ctime_ns):
                    raise error_cls('target replaced during publication')
                os.replace(tmp.name, target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return backup.name


def write_bytes(root: str | Path, src: SourceFile, data: bytes, *,
                error_cls: type[Exception]) -> str:
    """Back up the bytes that were read, then replace the file atomically.

    Returns the backup path. Raises `error_cls` if the file changed on disk
    after it was read; the temp file is removed in that case.
    """
    if reviewed.get() is None:
        from .governed import direct_write
        try:
            return direct_write(root,src,data,error_cls)
        except (OSError,ValueError) as exc:
            raise error_cls(str(exc)) from exc
    if pin:=reviewed.get():
        if src.rel==pin[0]:
            if src.sha256!=pin[1] or sha256_bytes(data)!=pin[2]:
                raise error_cls('stale reviewed candidate')
        elif src.rel=='program.json' and pin[3]:
            import json
            if json.loads(data)['head']!=pin[3]:
                raise error_cls('stale graph candidate')
        else:
            raise error_cls('unexpected write outside reviewed resource')
    backup_dir = state_path(root, "edits", "backups")
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = None
    for _ in range(_BACKUP_ATTEMPTS):
        candidate = backup_dir / (
            f"{time.strftime('%Y%m%d-%H%M%S')}_"
            f"{time.time_ns() % 1_000_000_000:09d}_"
            f"{src.sha256[:12]}_{src.path.name}")
        try:
            with open(candidate, "xb") as fh:
                fh.write(src.raw)
        except FileExistsError:
            continue
        backup = candidate
        break
    if backup is None:
        raise error_cls("could not create a unique backup file")

    fd, tmp_name = tempfile.mkstemp(
        dir=str(src.path.parent), prefix=f".{src.path.name}.",
        suffix=".ozagia_tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, stat.S_IMODE(src.mode))
        prior=src.path.lstat()
        if not stat.S_ISREG(prior.st_mode) or sha256_bytes(_current_bytes(src.path)) != src.sha256:
            raise error_cls(
                "stale base: file changed on disk after it was read; "
                "re-read and retry")
        current=src.path.lstat()
        if (prior.st_dev,prior.st_ino,prior.st_ctime_ns)!=(current.st_dev,current.st_ino,current.st_ctime_ns):
            raise error_cls('stale base: target changed during final read')
        os.replace(tmp, src.path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    try:
        dir_fd = os.open(str(src.path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass
    return str(backup)


__all__ = [
    "SourceFile",
    "LINE_BREAK_RE",
    "check_base",
    "detect_newline",
    "encode_text",
    "line_starts",
    "normalize_newlines",
    "read_source",
    "sha256_bytes",
    "write_source",
]
