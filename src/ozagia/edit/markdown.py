"""Compatibility surface for the shared SDK Markdown editor."""

from ozagia.integrations.ozma._delta.markdown_graph import (
    Section as Section,
    headings as headings,
    outline_markdown as outline_markdown,
    _apply_ops as _apply_ops,
)


def apply_markdown_edit_script(root, script, *, write=False):
    from .dispatch import apply_edit_script, adapter_for, CodeEditError

    if not isinstance(script, dict) or adapter_for(script.get("file")) != "markdown":
        raise CodeEditError("markdown adapter only handles .md/.markdown")
    return apply_edit_script(root, script, write=write)
