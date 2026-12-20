"""Round-trip the tracked corpus. Only --cargo runs the trusted Rust example."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from ozagia.program_graph import evidence, model, semantics, storage, syntax

ROOT = Path(__file__).resolve().parents[1]


def repository_roundtrips():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "src/ozagia", "rust"], cwd=ROOT
    ).split(b"\0")
    files = total = opaque = 0
    failures = []
    start = time.perf_counter()
    for name in paths:
        path = ROOT / os.fsdecode(name)
        if path.suffix not in (".rs", ".py") or path.is_symlink():
            continue
        files += 1
        raw = path.read_bytes()
        total += len(raw)
        tree = syntax.parse(os.fsdecode(name), raw)
        opaque += tree["parser_status"] != "available"
        if syntax.project(json.loads(json.dumps(tree, sort_keys=True))) != raw:
            failures.append(str(path.relative_to(ROOT)))
        del tree
    return dict(
        files=files,
        bytes=total,
        opaque=opaque,
        failures=failures,
        seconds=round(time.perf_counter() - start, 3),
    )


def cargo_trials():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "example"
        shutil.copytree(
            ROOT / "examples/program-graph",
            root,
            ignore=shutil.ignore_patterns("target", ".ozagia"),
        )
        env = dict(os.environ, CARGO_TARGET_DIR=str(Path(temp) / "target"))
        metadata = json.loads(
            subprocess.check_output(
                ["cargo", "metadata", "--locked", "--offline", "--format-version", "1"],
                cwd=root,
                env=env,
            )
        )
        rustc = subprocess.check_output(["rustc", "-vV"], text=True)
        target = next(line.split()[1] for line in rustc.splitlines() if line.startswith("host:"))
        context = semantics.cargo_context(metadata, target=target, features=[], toolchain=rustc)
        contracts = json.loads((root / "contracts.json").read_bytes())
        initial = storage.load(root)
        (node,) = [
            k for k, n in model.current(initial)["nodes"].items() if n["kind"] == "integer_literal"
        ]
        command = ["cargo", "test", "--offline", "--locked"]

        def validate(doc, should_pass):
            if storage.status(root)["drift"] or storage.load(root)["head"] != doc["head"]:
                raise RuntimeError("projection mismatch")
            plan = evidence.validation_plan(
                doc, context, metadata["workspace_members"][0], [node], contracts
            )
            start = time.perf_counter()
            run = subprocess.run(command, cwd=root, env=env, capture_output=True)
            elapsed = (time.perf_counter() - start) * 1000
            if (run.returncode == 0) != should_pass or (
                not should_pass and b"admission_boundary ... FAILED" not in run.stdout
            ):
                raise RuntimeError((run.stdout + run.stderr).decode(errors="replace"))
            return evidence.attach_result(
                plan,
                revision=doc["head"],
                fingerprint=context["fingerprint"],
                command=command,
                passed=should_pass,
                elapsed_ms=round(elapsed, 2),
            )["results"][0]

        doc = initial
        validate(doc, True)
        for i in range(5):
            noop = validate(doc, True)
            start = time.perf_counter()
            changed = model.edit(
                doc, doc["head"], [{"op": "integer", "id": node, "before": "8", "after": "9"}]
            )
            storage.commit(root, doc["head"], changed, apply=True)
            failure = validate(changed, False)
            latency = round((time.perf_counter() - start) * 1000, 2)
            doc = model.restore(changed, changed["head"], initial["head"])
            storage.commit(root, changed["head"], doc, apply=True)
            restored = validate(doc, True)
            print(
                json.dumps(
                    dict(
                        iteration=i + 1,
                        noop=noop,
                        edit_to_result_ms=latency,
                        rejected=failure,
                        restored=restored,
                    )
                )
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cargo", action="store_true")
    args = parser.parse_args()
    corpus = repository_roundtrips()
    print(json.dumps(corpus), flush=True)
    if corpus["failures"] or not corpus["files"] or corpus["opaque"]:
        raise SystemExit("incomplete round-trip corpus or missing Tree-sitter parsers")
    if args.cargo:
        cargo_trials()
