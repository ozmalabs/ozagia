"""UTF-8 Braille-pattern ANSI renderings of the Ozma Labs logos."""

from importlib.resources import files

SCALES = ("small", "medium", "large")
CONTRASTS = ("low", "high")
FRAME_COUNT = 6


def _asset(scale: str, contrast: str, frame: int | None = None) -> str:
    if scale not in SCALES:
        raise ValueError(f"unknown logo scale {scale!r}; expected one of {SCALES}")
    if contrast not in CONTRASTS:
        raise ValueError(f"unknown logo contrast {contrast!r}; expected one of {CONTRASTS}")
    suffix = f"-frame-{frame}" if frame is not None else ""
    contrast_suffix = "" if contrast == "low" else "-high"
    return files(__package__).joinpath(
        f"logo-{scale}{suffix}{contrast_suffix}.ans"
    ).read_text(encoding="utf-8")


def get_logo(scale: str = "medium", contrast: str = "low") -> str:
    """Return the dot-matrix logo at the requested scale and contrast."""
    return _asset(scale, contrast)


def get_animation_frames(scale: str = "large", contrast: str = "low") -> tuple[str, ...]:
    """Return six facet-highlight frames at the requested scale and contrast."""
    return tuple(_asset(scale, contrast, frame) for frame in range(1, FRAME_COUNT + 1))


def get_ozagia_logo(scale: str = "medium", contrast: str = "low") -> str:
    """Return the Ozagia hexagon mark without the Ozma wordmark."""
    return _ozagia_asset(scale, contrast)


def get_ozagia_animation_frames(
    scale: str = "large", contrast: str = "low"
) -> tuple[str, ...]:
    """Return six animated frames of the Ozagia hexagon mark."""
    return tuple(
        _ozagia_asset(scale, contrast, frame)
        for frame in range(1, FRAME_COUNT + 1)
    )


def _ozagia_asset(scale: str, contrast: str, frame: int | None = None) -> str:
    if scale not in SCALES:
        raise ValueError(f"unknown logo scale {scale!r}; expected one of {SCALES}")
    if contrast not in CONTRASTS:
        raise ValueError(f"unknown logo contrast {contrast!r}; expected one of {CONTRASTS}")
    suffix = f"-frame-{frame}" if frame is not None else ""
    contrast_suffix = "" if contrast == "low" else "-high"
    return files(__package__).joinpath(
        f"logo-ozagia-{scale}{suffix}{contrast_suffix}.ans"
    ).read_text(encoding="utf-8")
