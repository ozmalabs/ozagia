#!/usr/bin/env python3
"""Compare the opt-in Rust view CLI with the Python CLI on isolated inputs."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(command: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, check=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rust-binary", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    repo = args.repo.resolve()
    rust_binary = args.rust_binary.resolve()
    base_env = dict(os.environ)
    base_env["PYTHONPATH"] = str(repo / "src") + os.pathsep + base_env.get("PYTHONPATH", "")
    base_env.pop("OZAGIA_ROOT", None)
    base_env.pop("OZAGIA_STATE_DIR", None)
    base_env.pop("PYTHONINTMAXSTRDIGITS", None)

    graph_data = (
        '{"version":2,"nodes":[{"id":"r","type":"Repo","attrs":{"name":"demo"}},'
        '{"id":"a","type":"File","attrs":{"name":"a.py","path":"a.py"}},'
        '{"id":"b","type":"File","attrs":{"name":"b.py","path":"b.py"}}],'
        '"edges":[{"src":"r","tgt":"a","type":"contains"},'
        '{"src":"r","tgt":"b","type":"contains"}]}'
    )
    failures: list[str] = []
    known_diagnostic_differences: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ozagia-view-cli-parity-") as temporary:
        root = Path(temporary) / "repo"
        state = root / ".ozagia"
        state.mkdir(parents=True)
        (state / "graph.json").write_text(graph_data, encoding="utf-8")
        (root / "malformed.json").write_text('{"version":', encoding="utf-8")
        (root / "array.json").write_text("[]", encoding="utf-8")
        (root / "invalid-utf8.json").write_bytes(b"{\xe2(}")
        (root / "graph-directory").mkdir()
        graph_edge_cases = {
            "json-empty": "",
            "json-eof-object": '{"x":1',
            "json-eof-key": '{"x"',
            "json-eof-array": "[1",
            "json-eof-string": '"abc',
            "json-missing-value": '{"x":}',
            "json-bad-literal": '{"x":flase}',
            "json-trailing-data": "{} {}",
            "json-trailing-comma-object": '{"x":1,}',
            "json-trailing-comma-array": "[1,]",
            "json-invalid-escape": '{"x":"\\q"}',
            "json-missing-colon": '{"x" 1}',
            "json-leading-zero": "01",
            "json-leading-zero-array": "[01]",
            "json-incomplete-decimal": "1.",
            "json-incomplete-exponent": "1e",
            "json-incomplete-unicode-escape": '"\\u',
            "json-short-unicode-escape": '"\\u12',
            "json-invalid-unicode-escape": '"\\u12xz"',
            "json-truncated-null": "nul",
            "json-truncated-true": "tru",
            "json-truncated-false": "fals",
            "json-incomplete-negative-number": "-.",
            "json-unquoted-object-key": "{a:1}",
            "json-double-object-comma": '{"a":1,,"b":2}',
            "json-object-eof-after-comma": '{"a":1,',
            "python-json-nan-scalar": "NaN",
            "python-json-positive-infinity-scalar": "Infinity",
            "python-json-negative-infinity-scalar": "-Infinity",
        }
        for name, content in graph_edge_cases.items():
            (root / f"{name}.json").write_text(content, encoding="utf-8")
        cases = [
            ("help", ["--help"]),
            ("unknown-option", ["--no-such-option"]),
            ("invalid-format", ["--format", "xml"]),
            ("missing-option-value", ["--graph"]),
            ("option-token-as-value", ["--aperture", "--root", str(root)]),
            ("unknown-dash-value", ["--aperture", "-mystery"]),
            ("negative-aperture-value", ["--aperture", "-1", "--root", str(root)]),
            ("invalid-depth-value", ["--depth", "many"]),
            ("dash-depth-value", ["--depth", "-mystery"]),
            ("decimal-looking-depth-value", ["--depth", "-1.5"]),
            ("underscored-depth", ["--depth", "1_000", "--node", "r", "--root", str(root)]),
            ("unicode-decimal-depth", ["--depth", "١٢٣", "--node", "r", "--root", str(root)]),
            ("fullwidth-decimal-depth", ["--depth", "１２３", "--node", "r", "--root", str(root)]),
            ("unicode-space-depth", ["--depth", "\u00a07\u00a0", "--node", "r", "--root", str(root)]),
            ("large-positive-depth", ["--depth", "9" * 400, "--node", "r", "--root", str(root)]),
            ("large-negative-depth", ["--depth", "-" + "9" * 400, "--root", str(root)]),
            ("overlong-depth", ["--depth", "9" * 4301]),
            ("abbreviated-format", ["--for=json", "--list-apertures", "--root", str(root)]),
            ("abbreviated-aperture", ["--ap=architecture", "--root", str(root)]),
            ("ambiguous-option", ["--f", "json"]),
            ("list-json", ["--list-apertures", "--format", "json", "--root", str(root)]),
            ("view-json", ["--aperture", "architecture", "--format", "json", "--root", str(root)]),
            ("view-html", ["--aperture", "architecture", "--format", "html", "--root", str(root)]),
            ("graph-path-dotdot", ["--graph", str(root / ".ozagia" / ".." / ".ozagia" / "graph.json"), "--root", str(root)]),
            ("scoped-view", ["--aperture", "architecture", "--node", "b", "--depth", "0", "--root", str(root)]),
            ("negative-depth", ["--depth", "-1", "--root", str(root)]),
            ("unknown-aperture", ["--aperture", "not-there", "--root", str(root)]),
            ("missing-graph", ["--graph", str(root / "missing.json"), "--root", str(root)]),
            ("malformed-json", ["--graph", str(root / "malformed.json"), "--root", str(root)]),
            *((name, ["--graph", str(root / f"{name}.json"), "--root", str(root)]) for name in graph_edge_cases),
            ("non-object-json", ["--graph", str(root / "array.json"), "--root", str(root)]),
            ("invalid-utf8-graph", ["--graph", str(root / "invalid-utf8.json"), "--root", str(root)]),
            ("directory-graph", ["--graph", str(root / "graph-directory"), "--root", str(root)]),
        ]
        for name, options in cases:
            python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=root, env=base_env)
            rust_result = run([str(rust_binary), *options], cwd=root, env=base_env)
            exact_match = (python_result.returncode, python_result.stdout, python_result.stderr) == (
                rust_result.returncode, rust_result.stdout, rust_result.stderr
            )
            if not exact_match:
                failures.append(
                    f"{name}: status {python_result.returncode}/{rust_result.returncode}; "
                    f"stdout_equal={python_result.stdout == rust_result.stdout}; "
                    f"stderr_equal={python_result.stderr == rust_result.stderr}; "
                    f"python_stderr={python_result.stderr[:1200]!r}; rust_stderr={rust_result.stderr[:1200]!r}; "
                    f"python_stdout={python_result.stdout[:1200]!r}; rust_stdout={rust_result.stdout[:1200]!r}"
                )

        for name, digit_limit, digit_count in [
            ("depth-int-limit-640-accepted", "640", 640),
            ("depth-int-limit-640-rejected", "640", 641),
            ("depth-int-limit-disabled", "0", 5000),
        ]:
            case_env = {**base_env, "PYTHONINTMAXSTRDIGITS": digit_limit}
            options = ["--depth", "9" * digit_count, "--list-apertures", "--root", str(root)]
            python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=root, env=case_env)
            rust_result = run([str(rust_binary), *options], cwd=root, env=case_env)
            if (python_result.returncode, python_result.stdout, python_result.stderr) != (
                rust_result.returncode, rust_result.stdout, rust_result.stderr
            ):
                failures.append(f"{name}: PYTHONINTMAXSTRDIGITS behavior differs")

        custom_state = root / "custom-state"
        custom_state.mkdir()
        (custom_state / "graph.json").write_text(graph_data, encoding="utf-8")
        relative_state_env = {
            **base_env,
            "OZAGIA_ROOT": str(root),
            "OZAGIA_STATE_DIR": "custom-state",
        }
        python_result = run([sys.executable, "-m", "ozagia.view_cli"], cwd=root, env=relative_state_env)
        rust_result = run([str(rust_binary)], cwd=root, env=relative_state_env)
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            failures.append("environment-relative-state: status/stdout/stderr differ")

        dotdot_state_env = {
            **base_env,
            "OZAGIA_ROOT": str(root),
            "OZAGIA_STATE_DIR": "custom-state/../custom-state",
        }
        python_result = run([sys.executable, "-m", "ozagia.view_cli"], cwd=root, env=dotdot_state_env)
        rust_result = run([str(rust_binary)], cwd=root, env=dotdot_state_env)
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            failures.append("environment-state-dotdot: status/stdout/stderr differ")

        absolute_state_env = {
            **base_env,
            "OZAGIA_ROOT": str(root),
            "OZAGIA_STATE_DIR": str(state),
        }
        python_result = run([sys.executable, "-m", "ozagia.view_cli"], cwd=root, env=absolute_state_env)
        rust_result = run([str(rust_binary)], cwd=root, env=absolute_state_env)
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            failures.append("environment-absolute-state: status/stdout/stderr differ")

        explicit_root = Path(temporary) / "explicit-root"
        (explicit_root / "custom-state").mkdir(parents=True)
        (explicit_root / "custom-state" / "graph.json").write_text(graph_data, encoding="utf-8")
        python_result = run(
            [sys.executable, "-m", "ozagia.view_cli", "--root", str(explicit_root)],
            cwd=root,
            env=relative_state_env,
        )
        rust_result = run(
            [str(rust_binary), "--root", str(explicit_root)],
            cwd=root,
            env=relative_state_env,
        )
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            failures.append("explicit-root-overrides-environment: status/stdout/stderr differ")

        override_root = Path(temporary) / "override-repo"
        (override_root / "ozagia" / "apertures").mkdir(parents=True)
        (override_root / ".ozagia").mkdir()
        (override_root / ".ozagia" / "graph.json").write_text(graph_data, encoding="utf-8")
        (override_root / "ozagia" / "apertures" / "architecture.toml").write_text(
            'title = "Customized architecture"\n', encoding="utf-8"
        )
        options = ["--list-apertures", "--format", "json", "--root", str(override_root)]
        python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=override_root, env=base_env)
        rust_result = run([str(rust_binary), *options], cwd=override_root, env=base_env)
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            failures.append("repository-aperture: status/stdout/stderr differ")

        broken_root = Path(temporary) / "broken-aperture-repo"
        broken_apertures = broken_root / "ozagia" / "apertures"
        broken_apertures.mkdir(parents=True)
        (broken_apertures / "broken.toml").write_text("title = [\n", encoding="utf-8")
        options = ["--list-apertures", "--format", "json", "--root", str(broken_root)]
        python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=broken_root, env=base_env)
        rust_result = run([str(rust_binary), *options], cwd=broken_root, env=base_env)
        if (python_result.returncode, python_result.stdout, python_result.stderr) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr
        ):
            python_source = python_result.stderr.split(": Invalid value", 1)[0]
            rust_source = rust_result.stderr.split(": TOML parse error", 1)[0]
            if (
                python_result.returncode == rust_result.returncode == 2
                and not python_result.stdout
                and not rust_result.stdout
                and python_source == rust_source
                and ": Invalid value" in python_result.stderr
                and ": TOML parse error" in rust_result.stderr
            ):
                known_diagnostic_differences.append("broken-aperture")
            else:
                failures.append(
                    "broken-aperture: status/source attribution differs; "
                    f"python={python_result.stderr[:600]!r}; rust={rust_result.stderr[:600]!r}"
                )

        output_path = root / "reports" / "view.html"
        options = ["--aperture", "architecture", "--format", "html", "--root", str(root), "--out", str(output_path)]
        python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=root, env=base_env)
        python_bytes = output_path.read_bytes() if output_path.exists() else None
        output_path.unlink(missing_ok=True)
        rust_result = run([str(rust_binary), *options], cwd=root, env=base_env)
        rust_bytes = output_path.read_bytes() if output_path.exists() else None
        if (python_result.returncode, python_result.stdout, python_result.stderr, python_bytes) != (
            rust_result.returncode, rust_result.stdout, rust_result.stderr, rust_bytes
        ):
            failures.append(
                "html-file: status/stdout/stderr equal="
                f"{(python_result.returncode, python_result.stdout, python_result.stderr) == (rust_result.returncode, rust_result.stdout, rust_result.stderr)}; "
                f"file_bytes_equal={python_bytes == rust_bytes}"
            )

        if os.name != "nt":
            symlink_target = root / "outside-report.html"
            symlink_output = root / "reports" / "linked.html"
            symlink_target.write_text("leave this target alone", encoding="utf-8")
            symlink_output.symlink_to(symlink_target)
            options = ["--aperture", "architecture", "--format", "html", "--root", str(root), "--out", str(symlink_output)]
            python_result = run([sys.executable, "-m", "ozagia.view_cli", *options], cwd=root, env=base_env)
            python_bytes = symlink_output.read_bytes() if symlink_output.exists() else None
            python_target_bytes = symlink_target.read_bytes()
            symlink_output.unlink(missing_ok=True)
            symlink_output.symlink_to(symlink_target)
            rust_result = run([str(rust_binary), *options], cwd=root, env=base_env)
            rust_bytes = symlink_output.read_bytes() if symlink_output.exists() else None
            rust_target_bytes = symlink_target.read_bytes()
            if (python_result.returncode, python_result.stdout, python_result.stderr, python_bytes, python_target_bytes) != (
                rust_result.returncode, rust_result.stdout, rust_result.stderr, rust_bytes, rust_target_bytes
            ):
                failures.append("html-file-symlink: destination replacement or target preservation differs")

    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    if known_diagnostic_differences:
        print(
            "view CLI parity passed; implementation-specific parser wording differs for: "
            + ", ".join(known_diagnostic_differences)
        )
    else:
        print("view CLI Python/Rust outputs match for all cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
