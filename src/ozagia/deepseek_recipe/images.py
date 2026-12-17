"""Image fetching, validation, preprocessing and DeepSeek V4.1 token counts.

The upstream Python bindings use Rust/reqwest/OpenCV.  This pure-standard-
library implementation validates and measures the same PNG/JPEG/GIF/WebP inputs,
supports an optional Pillow preprocessor, enforces destination filters for
fetched URLs and implements the V4.1 image token specification.  It does not
perform network requests unless an external image URL is resolved.
"""
from __future__ import annotations

import base64
import binascii
import math
import socket
import struct
import sys
import types
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .core import (
    BytesImageSource,
    CalcResizeError,
    DataUrlImageSource,
    ImageError,
    ImageSource,
    UNSUPPORTED_IMAGE_ERROR_MESSAGE,
    UrlImageSource,
)

MAX_IMAGE_URL_LEN = 8192
DEFAULT_MAX_IMAGE_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_IMAGES = 20
DEFAULT_MAX_TOTAL_IMAGE_BYTES = 50 * 1024 * 1024
_MAX_DIMENSION_PX = 16384


# --------------------------------------------------------------------------- #
# V4.1 image token specification
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ResizeResult:
    n_llm_h: int
    n_llm_w: int
    best_height: int
    best_width: int
    token_count: int


class ImageTokenSpec:
    """DeepSeek V4.1 image token specification (14px patches, 3x downsample)."""

    def __init__(self, *, patch_size: int = 14, downsample_ratio: int = 3,
                 max_token_count: int = 1024, min_pixels: int = 544 * 544) -> None:
        self.patch_size = patch_size
        self.downsample_ratio = downsample_ratio
        self.max_token_count_value = max_token_count
        self.min_pixels = min_pixels

    @classmethod
    def v41(cls) -> "ImageTokenSpec":
        return cls()

    def max_token_count(self) -> int:
        return self.max_token_count_value

    def calc_token_count(self, width: int, height: int) -> int:
        return self.calc_resize(width, height).token_count

    def is_image_valid(self, width: int, height: int) -> bool:
        try:
            result = self.calc_resize(width, height)
        except CalcResizeError:
            return False
        return result.best_width == width and result.best_height == height

    def calc_resize(self, width: int, height: int) -> ResizeResult:
        result = self._calc_once(width, height)
        for _ in range(1, 10):
            nxt = self._calc_once(result.best_width, result.best_height)
            if nxt == result:
                return result
            result = nxt
        raise CalcResizeError(
            "image resize did not converge after 10 iterations, "
            f"last result: {result!r}")

    def _calc_once(self, width: int, height: int) -> ResizeResult:
        current = width * height
        if 0 < current < self.min_pixels:
            ratio = math.sqrt(self.min_pixels / current)
            width = int(width * ratio)
            height = int(height * ratio)
        best_width = ((width + self.patch_size - 1) // self.patch_size) * self.patch_size
        best_height = ((height + self.patch_size - 1) // self.patch_size) * self.patch_size
        result = self._resize_result(best_height, best_width)
        if result.token_count > self.max_token_count_value:
            result = self._solve_ratio(height, width, self.max_token_count_value)
        return result

    def _resize_result(self, best_height: int, best_width: int) -> ResizeResult:
        n_h = ((best_height // self.patch_size + self.downsample_ratio - 1)
               // self.downsample_ratio)
        n_w = ((best_width // self.patch_size + self.downsample_ratio - 1)
               // self.downsample_ratio)
        return ResizeResult(n_h, n_w, best_height, best_width,
                            n_h * (n_w + 1) + 2)

    def _solve_ratio(self, height: int, width: int, max_tokens: int) -> ResizeResult:
        if width == 0 or height == 0:
            return self._resize_result(0, 0)
        ratio = height / width
        max_w_float = math.sqrt((max_tokens - 2.0) / ratio + 0.25) - 0.5
        max_h_float = max_w_float * ratio
        if max_w_float < 1.0:
            max_w = 1
            max_h = (max_tokens - 2) // (max_w + 1)
            best_width = max_w * self.patch_size * self.downsample_ratio
            best_height = max_h * self.patch_size * self.downsample_ratio
        elif max_h_float < 1.0:
            max_h = 1
            max_w = (max_tokens - 2) // max_h - 1
            best_width = max_w * self.patch_size * self.downsample_ratio
            best_height = max_h * self.patch_size * self.downsample_ratio
        else:
            max_w = int(max_w_float)
            max_h = int(max_h_float)
            beta_w = (max_w * self.patch_size * self.downsample_ratio) / width
            beta_h = (max_h * self.patch_size * self.downsample_ratio) / height
            beta = min(beta_w, beta_h)
            best_width = int(width * beta / self.patch_size) * self.patch_size
            best_height = int(height * beta / self.patch_size) * self.patch_size
        return self._resize_result(best_height, best_width)


# --------------------------------------------------------------------------- #
# Image parsing
# --------------------------------------------------------------------------- #
def _image_dimensions(data: bytes) -> tuple[int, int] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        if width > 0 and height > 0:
            return width, height
        return None
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        width, height = struct.unpack("<HH", data[6:10])
        if width > 0 and height > 0:
            return width, height
        return None
    if data.startswith(b"RIFF") and len(data) >= 30 and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return width, height
        if chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return width, height
        if chunk == b"VP8 " and len(data) >= 30:
            if data[23:26] == b"\x9d\x01\x2a":
                width = int.from_bytes(data[26:28], "little") & 0x3FFF
                height = int.from_bytes(data[28:30], "little") & 0x3FFF
                return width, height
        return None
    if data.startswith(b"\xff\xd8"):
        index = 2
        while index + 4 <= len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            if index + 4 > len(data):
                break
            length = int.from_bytes(data[index + 2:index + 4], "big")
            if length < 2 or index + 2 + length > len(data):
                break
            if 0xC0 <= marker <= 0xCF and marker not in (
                    0xC4, 0xC8, 0xCC):
                if index + 9 <= len(data):
                    height = int.from_bytes(data[index + 5:index + 7], "big")
                    width = int.from_bytes(data[index + 7:index + 9], "big")
                    if width > 0 and height > 0:
                        return width, height
                return None
            index += 2 + length
        return None
    return None


def _parse_data_url(data_url: str) -> tuple[str, bytes]:
    if "base64," not in data_url or not data_url.startswith("data:"):
        raise ImageError("invalid data URL", kind="InvalidDataUrl")
    header, body = data_url.split(",", 1)
    meta = header[5:]
    parts = [part.strip() for part in meta.split(";")]
    mime = (parts[0] if parts else "").lower()
    if "base64" not in [part.lower() for part in parts[1:]]:
        raise ImageError("invalid data URL", kind="InvalidDataUrl")
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise ImageError("invalid base64 data", kind="InvalidDataUrl") from None
    return mime, data


def _fallback_webp(width: int, height: int) -> bytes:
    """Build a WebP-container header when no image codec is installed.

    Pillow (the optional ``image`` extra) provides a real WebP encode; the
    standard-library fallback preserves dimensions for token accounting.
    """
    vp8x = (b"\x00\x00\x00\x00"
            + max(0, width - 1).to_bytes(3, "little")
            + max(0, height - 1).to_bytes(3, "little"))
    body = b"WEBP" + b"VP8X" + len(vp8x).to_bytes(4, "little") + vp8x
    return b"RIFF" + len(body).to_bytes(4, "little") + body


@dataclass(frozen=True)
class ImageInfo:
    data: bytes
    width: int
    height: int


class MultiModalData:
    def __init__(self, images: Iterable[ImageInfo] | None = None) -> None:
        self._images = list(images or [])
        for image in self._images:
            if not isinstance(image, ImageInfo):
                raise TypeError("images must contain ImageInfo")

    @property
    def images(self) -> list[ImageInfo]:
        return list(self._images)

    def is_empty(self) -> bool:
        return not self._images

    def image_token_adjustment(self) -> int:
        spec = ImageTokenSpec.v41()
        adjustment = 0
        for image in self._images:
            adjustment += spec.calc_token_count(image.width, image.height) - 1
        return adjustment


class ImageQuota:
    def __init__(self, *, max_images: int = DEFAULT_MAX_IMAGES,
                 max_total_bytes: int = DEFAULT_MAX_TOTAL_IMAGE_BYTES) -> None:
        self._max_images = max_images
        self._max_total_bytes = max_total_bytes
        self._image_count = 0
        self._byte_size = 0

    def image_count(self) -> int:
        return self._image_count

    def byte_size(self) -> int:
        return self._byte_size

    def _record(self, images: list[ImageInfo]) -> None:
        count = self._image_count + len(images)
        size = self._byte_size + sum(len(image.data) for image in images)
        if count > self._max_images:
            raise ImageError(
                f"Too many images: {count} exceeds limit {self._max_images}",
                kind="TooManyImages")
        if size > self._max_total_bytes:
            raise ImageError(
                f"Total image size {size} exceeds limit {self._max_total_bytes}",
                kind="TotalSizeTooLarge")
        self._image_count = count
        self._byte_size = size


@dataclass(frozen=True)
class PreprocessOptions:
    detail: str = "high"
    max_dimension_px: int = _MAX_DIMENSION_PX
    low_detail_max_dimension_px: int = 1024

    def __post_init__(self) -> None:
        if self.detail not in ("low", "high", "original", "auto"):
            raise ValueError(
                f"invalid detail {self.detail!r}; expected \"low\", \"high\", "
                "\"original\", or \"auto\"")


class OpenCvImagePreprocessor:
    """Validate and optionally re-encode image bytes to WebP.

    When Pillow is installed it resizes for the V4.1 patch grid and encodes
    WebP.  Without Pillow the original validated bytes and dimensions are kept.
    """

    def preprocess(self, data: bytes, options: PreprocessOptions | None = None) -> ImageInfo:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("image data must be bytes")
        data = bytes(data)
        if not data:
            raise ImageError("empty image", kind="EmptyImage")
        dimensions = _image_dimensions(data)
        if dimensions is None:
            raise ImageError(
                UNSUPPORTED_IMAGE_ERROR_MESSAGE, kind="UnsupportedMediaType")
        width, height = dimensions
        max_dimension = options.max_dimension_px if options else _MAX_DIMENSION_PX
        if width > max_dimension or height > max_dimension:
            raise ImageError(
                f"image dimensions {width}x{height} exceed limit",
                kind="ImageDimensionsTooLarge")
        detail = options.detail if options else "high"
        try:
            from PIL import Image as PILImage  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            return ImageInfo(_fallback_webp(width, height), width, height)
        except Exception:  # noqa: BLE001
            return ImageInfo(_fallback_webp(width, height), width, height)
        try:
            import io
            with PILImage.open(io.BytesIO(data)) as image:
                image = image.convert("RGB")
                if detail == "low":
                    limit = options.low_detail_max_dimension_px if options else 1024
                    if max(image.size) > limit:
                        image.thumbnail((limit, limit), PILImage.Resampling.LANCZOS)
                spec = ImageTokenSpec.v41()
                resize = spec.calc_resize(image.width, image.height)
                if resize.best_width > 0 and resize.best_height > 0:
                    image = image.resize(
                        (resize.best_width, resize.best_height),
                        PILImage.Resampling.LANCZOS)
                output = io.BytesIO()
                image.save(output, format="WEBP", quality=85)
                return ImageInfo(output.getvalue(), image.width, image.height)
        except Exception as exc:  # noqa: BLE001
            raise ImageError(
                f"{UNSUPPORTED_IMAGE_ERROR_MESSAGE} ({exc})",
                kind="Decode") from exc


def _filter_allows(destination_filter: Callable[[str, str], bool], host: str,
                   address: str, obj: Any) -> bool:
    try:
        result = destination_filter(host, address)
    except BaseException as exc:  # noqa: BLE001
        hook = sys.unraisablehook
        args = types.SimpleNamespace(
            exc_type=type(exc), exc_value=exc, exc_traceback=exc.__traceback__,
            err_msg="Exception ignored in destination filter",
            object=obj)
        try:
            hook(args)
        except Exception:  # noqa: BLE001
            pass
        return False
    if not isinstance(result, bool):
        exc = TypeError("destination_filter must return bool")
        hook = sys.unraisablehook
        args = types.SimpleNamespace(
            exc_type=type(exc), exc_value=exc, exc_traceback=None,
            err_msg="Exception ignored in destination filter", object=obj)
        try:
            hook(args)
        except Exception:  # noqa: BLE001
            pass
        return False
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ReqwestImageFetcher:
    """Download image URLs with optional SSRF destination filtering."""

    def __init__(self, max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
                 destination_filter: Callable[[str, str], bool] | None = None) -> None:
        self._max_bytes = int(max_bytes)
        self._destination_filter = destination_filter

    @staticmethod
    def with_max_bytes(max_bytes: int) -> "ReqwestImageFetcher":
        return ReqwestImageFetcher(max_bytes)

    def with_destination_filter(self, destination_filter: Any) -> "ReqwestImageFetcher":
        if not callable(destination_filter):
            raise TypeError("destination_filter must be callable")
        return ReqwestImageFetcher(self._max_bytes, destination_filter)

    def _validate_url(self, url: str, *, prefix: str = "image[0]") -> None:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ImageError(
                f"{prefix}: Failed to download image from {url}",
                kind="InvalidUrl")
        if self._destination_filter is not None:
            host = parsed.hostname
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            try:
                infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            except OSError:
                raise ImageError(
                    f"{prefix}: Failed to download image from {url}",
                    kind="Fetch") from None
            addresses = []
            for info in infos:
                addr = info[4][0]
                if addr not in addresses:
                    addresses.append(addr)
            if not addresses:
                raise ImageError(
                    f"{prefix}: Failed to download image from {url}",
                    kind="DestinationRejected")
            allowed = [
                address for address in addresses
                if _filter_allows(self._destination_filter, host, address,
                                  self._destination_filter)
            ]
            if not allowed:
                raise ImageError(
                    f"{prefix}: Failed to download image from {url}",
                    kind="DestinationRejected")

    def fetch(self, url: str, *, _prefix: str = "image[0]") -> bytes:
        if not isinstance(url, str):
            raise TypeError("url must be a string")
        current = url
        for _ in range(10):
            try:
                self._validate_url(current, prefix=_prefix)
            except ImageError as exc:
                if current != url:
                    raise ImageError(
                        f"{_prefix}: Failed to download image from {url}",
                        kind=exc.kind, retryable=exc.is_retryable) from None
                raise
            handlers: list[Any] = [_NoRedirect()]
            if self._destination_filter is not None:
                handlers.append(urllib.request.ProxyHandler({}))
            opener = urllib.request.build_opener(*handlers)
            request = urllib.request.Request(current)
            try:
                with opener.open(request, timeout=20) as response:
                    data = response.read(self._max_bytes + 1)
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location")
                    if location:
                        current = urllib.parse.urljoin(current, location)
                        continue
                raise ImageError(
                    f"{_prefix}: Failed to download image from {current}",
                    kind="FetchStatus", retryable=exc.code >= 500) from None
            except (urllib.error.URLError, OSError):
                raise ImageError(
                    f"{_prefix}: Failed to download image from {current}",
                    kind="Fetch", retryable=True) from None
            if len(data) > self._max_bytes:
                raise ImageError(
                    f"{_prefix}: image exceeds {self._max_bytes} bytes",
                    kind="ImageTooLarge")
            return data
        raise ImageError(
            f"{_prefix}: too many redirects for {url}", kind="Fetch")


class ImageResolver:
    def __init__(self, fetcher: ReqwestImageFetcher,
                 preprocessor: OpenCvImagePreprocessor) -> None:
        if not isinstance(fetcher, ReqwestImageFetcher):
            raise TypeError("fetcher must be a ReqwestImageFetcher")
        if not isinstance(preprocessor, OpenCvImagePreprocessor):
            raise TypeError("preprocessor must be an OpenCvImagePreprocessor")
        self._fetcher = fetcher
        self._preprocessor = preprocessor

    def resolve(self, sources: Iterable[ImageSource],
                quota: ImageQuota | None = None) -> MultiModalData:
        if quota is None:
            quota = ImageQuota()
        if not isinstance(quota, ImageQuota):
            raise TypeError("quota must be an ImageQuota")
        images: list[ImageInfo] = []
        for index, source in enumerate(sources):
            if not isinstance(source, ImageSource):
                raise TypeError("sources must contain ImageSource instances")
            location = (f"{source.path}.image[{index}]" if source.path
                        else f"image[{index}]")
            data: bytes
            media_type: str | None = None
            try:
                if isinstance(source, DataUrlImageSource):
                    try:
                        media_type, data = _parse_data_url(source.data_url)
                    except ImageError as exc:
                        raise ImageError(
                            f"{location}: {exc}", kind=exc.kind,
                            retryable=exc.is_retryable) from None
                    if media_type not in ("image/jpeg", "image/jpg", "image/png",
                                          "image/gif", "image/webp"):
                        raise ImageError(
                            f"{location}: {UNSUPPORTED_IMAGE_ERROR_MESSAGE}",
                            kind="UnsupportedMediaType")
                elif isinstance(source, UrlImageSource):
                    try:
                        data = self._fetcher.fetch(source.url, _prefix=location)
                    except ImageError as exc:
                        text = str(exc)
                        if not text.startswith(location):
                            text = f"{location}: Failed to download image from {source.url}"
                        raise ImageError(text, kind=exc.kind,
                                         retryable=exc.is_retryable) from None
                elif isinstance(source, BytesImageSource):
                    data = source.data
                else:
                    raise TypeError("unknown ImageSource type")
                if not data:
                    raise ImageError(f"{location}: empty image", kind="EmptyImage")
                try:
                    options = PreprocessOptions(detail=source.detail)
                    info = self._preprocessor.preprocess(data, options)
                except ImageError as exc:
                    if str(exc) == UNSUPPORTED_IMAGE_ERROR_MESSAGE:
                        text = f"{location}: {UNSUPPORTED_IMAGE_ERROR_MESSAGE}"
                        kind = "UnsupportedMediaType"
                    else:
                        text = f"{location}: {exc}"
                        kind = exc.kind
                    raise ImageError(text, kind=kind,
                                     retryable=exc.is_retryable) from None
                images.append(info)
            except ImageError as exc:
                if str(exc).startswith(location):
                    raise
                raise ImageError(f"{location}: {exc}", kind=exc.kind,
                                 retryable=exc.is_retryable) from None
        quota._record(images)
        return MultiModalData(images)


__all__ = [
    "ImageInfo", "ImageQuota", "ImageResolver", "ImageTokenSpec", "MultiModalData",
    "OpenCvImagePreprocessor", "PreprocessOptions", "ReqwestImageFetcher",
    "ResizeResult",
]
