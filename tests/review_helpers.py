"""Run positive edit fixtures through both public phases."""


def reviewed(root, script):
    from ozagia.edit.dispatch import apply_edit_script

    preview = apply_edit_script(root, script)
    return {**script, "review": preview["review"], "base_sha256": preview["base_sha256"]}


def reviewed_memory(mem, script, **kwargs):
    return mem.edit(reviewed(mem.raw_repo_root, script), **kwargs)


def reviewed_markdown(root, script, *, write):
    from ozagia.edit.markdown import apply_markdown_edit_script

    return apply_markdown_edit_script(root, reviewed(root, script), write=write)
