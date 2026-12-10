"""ASCII art logos for the Ozagia terminal workspace.

Styled after the Codex TUI header: compact, modern, using Unicode block
elements for a polished terminal appearance.
"""

# ozAGIa logo - compact block letter style (3 lines, ~24 chars wide)
OZAGIA_LOGO = [
    " ▗▄▖▗▖ ▗▖▗▖ ▗▖▗▄▄▖▗▄▄▖ ",
    "▐▌ ▐▌▐▌ ▐▌▐▌ ▐▌▐▌ ▐▌▐▌ ",
    " ▝▀▚▗▝▀▀▞▘▝▀▀▞▘▝▀▀▚▗▝▀▀",
]

# Ozma logo - compact block letter style (3 lines, ~20 chars wide)
OZMA_LOGO = [
    "▗▄▄▖▗▖ ▗▖▗▄▄▖▗▄▄▖▗▄▄▖ ",
    "▐▌ ▐▌▐▌ ▐▌ ▗▛▐▌▐▌▐▌▐▌ ",
    "▝▚▄▞▘▝▀▀▞▘▐▙▖▝▐▙▖▝▐▙▖",
]

# Combined header with both logos (3 lines, aligned)
COMBINED_HEADER = [
    " ▗▄▖▗▖ ▗▖▗▖ ▗▖▗▄▄▖▗▄▄▖  ▗▄▄▖▗▖ ▗▖▗▄▄▖▗▄▄▖▗▄▄▖  ",
    "▐▌ ▐▌▐▌ ▐▌▐▌ ▐▌▐▌ ▐▌▐▌  ▐▌ ▐▌▐▌ ▐▌▐▙▄▖▐▌▐▌▐▌  ",
    " ▝▀▚▗▝▀▀▞▘▝▀▀▞▘▝▀▀▚▗▝▀▀  ▝▀▚▗▝▀▀▞▘▝▀▚▗▝▀▘▝▀▘  ",
]

# Fallback single-line header for narrow terminals
SIMPLE_HEADER = "ozAGIa · Ozma · Workspace"

# Separator line
SEPARATOR = "─"


def get_header_lines(width: int) -> list[str]:
    """Keep both brands visible, using text when the combined mark won't fit."""
    if width >= max(map(len, COMBINED_HEADER)):
        return COMBINED_HEADER
    return [SIMPLE_HEADER[:width]]


# TUI splash screen for startup - Ozma logo with light background
OZMA_SPLASH_LINES = [
    "",
    "        ▗▄▄▖▗▖ ▗▖▗▄▄▖▗▄▄▖▗▄▄▖",
    "       ▐▌ ▐▌▐▌ ▐▌ ▗▛▐▌▐▌▐▌▐▌",
    "       ▝▚▄▞▘▝▀▀▞▘▐▙▖▝▐▙▖▝▐▙▖",
    "",
    "        Welcome to the Ozma Workspace",
    "",
]


def get_splash_screen() -> list[str]:
    """Return the Ozma splash screen for startup display."""
    return OZMA_SPLASH_LINES
