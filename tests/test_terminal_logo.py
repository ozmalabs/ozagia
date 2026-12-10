"""Tests for the terminal logo ASCII art module."""

from ozagia.harness.terminal_logo import (
    OZAGIA_LOGO,
    OZMA_LOGO,
    COMBINED_HEADER,
    SIMPLE_HEADER,
    OZMA_SPLASH_LINES,
    get_header_lines,
    get_splash_screen,
)


def test_ozagia_logo_has_three_lines():
    """Verify the ozAGIa logo has the expected structure."""
    assert len(OZAGIA_LOGO) == 3
    # All lines should have similar lengths for alignment
    lengths = [len(line) for line in OZAGIA_LOGO]
    assert max(lengths) - min(lengths) <= 2


def test_ozma_logo_has_three_lines():
    """Verify the Ozma logo has the expected structure."""
    assert len(OZMA_LOGO) == 3
    # All lines should have similar lengths for alignment
    lengths = [len(line) for line in OZMA_LOGO]
    assert max(lengths) - min(lengths) <= 2


def test_combined_header_has_three_lines():
    """Verify the combined header has the expected structure."""
    assert len(COMBINED_HEADER) == 3
    # All lines should have similar lengths for alignment
    lengths = [len(line) for line in COMBINED_HEADER]
    assert max(lengths) - min(lengths) <= 2


def test_get_header_lines_wide_terminal():
    """Test header selection for wide terminals (>= 50 chars)."""
    header = get_header_lines(80)
    assert header == COMBINED_HEADER
    assert len(header) == 3


def test_get_header_lines_medium_terminal():
    """Below the combined mark's width, text keeps both brands visible."""
    header = get_header_lines(40)
    assert header == [SIMPLE_HEADER]
    assert 'ozAGIa' in header[0] and 'Ozma' in header[0]


def test_get_header_lines_narrow_terminal():
    """Test header selection for narrow terminals (< 30 chars)."""
    header = get_header_lines(20)
    assert len(header) == 1
    assert header[0] == SIMPLE_HEADER[:20]


def test_logo_uses_unicode_block_characters():
    """Verify the logos use Unicode block drawing characters."""
    # Check that the logos contain Unicode block characters
    all_chars = ''.join(OZAGIA_LOGO + OZMA_LOGO + COMBINED_HEADER)
    # Unicode block characters are in the range U+2500 to U+259F
    block_chars = [c for c in all_chars if '\u2500' <= c <= '\u259f']
    assert len(block_chars) > 0, "Logos should use Unicode block drawing characters"


def test_simple_header_contains_product_names():
    """Verify the simple header contains both product names."""
    assert 'ozAGIa' in SIMPLE_HEADER
    assert 'Ozma' in SIMPLE_HEADER


def test_combined_header_lines_are_aligned():
    """Verify all lines in the combined header have the same length."""
    lengths = [len(line) for line in COMBINED_HEADER]
    assert len(set(lengths)) == 1, f"All lines should have equal length, got: {lengths}"


def test_splash_screen_has_content():
    """Verify the splash screen contains the Ozma logo and welcome message."""
    splash = get_splash_screen()
    assert len(splash) > 0, "Splash screen should have content"
    # Check that it contains the welcome message
    assert any('Welcome' in line for line in splash), "Splash should contain welcome message"
    # Check that it contains Ozma branding
    assert any('Ozma' in line for line in splash), "Splash should contain Ozma branding"


def test_splash_screen_uses_unicode_block_characters():
    """Verify the splash screen uses Unicode block characters for the logo."""
    splash_text = ''.join(OZMA_SPLASH_LINES)
    # Unicode block characters are in the range U+2500 to U+259F
    block_chars = [c for c in splash_text if '\u2500' <= c <= '\u259f']
    assert len(block_chars) > 0, "Splash screen should use Unicode block drawing characters"


def test_ozma_logo_consistency():
    """Verify the OZMA_SPLASH_LINES contains the OZMA_LOGO."""
    # The splash screen should include the Ozma logo
    splash_text = '\n'.join(OZMA_SPLASH_LINES)
    logo_text = '\n'.join(OZMA_LOGO)
    # Check that the logo appears in the splash (allowing for whitespace differences)
    logo_stripped = logo_text.strip()
    splash_stripped = splash_text.strip()
    assert logo_stripped in splash_stripped or any(
        logo_line.strip() in splash_stripped for logo_line in OZMA_LOGO
    ), "Splash screen should include the Ozma logo"
