"""Local program-graph commands. Never invoke a target or compiler."""

import argparse
import base64
import json
import sys
from pathlib import Path

from . import agents, evidence, model, semantics, storage, syntax


def main(argv=None):
    cli = argparse.ArgumentParser(prog="python -m ozagia.program_graph")
    cli.add_argument("--root", type=Path, default=Path.cwd())
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect", help="source-owned import to stdout").add_argument(
        "path", type=Path
    )
    commands.add_parser("status")
    session = commands.add_parser(
        "session", help="local JSON-lines session; one process per editor"
    )
    session.add_argument(
        "--cargo",
        action="store_true",
        help="allow explicit execution of trusted Rust tests and publication",
    )
    commands.add_parser("watch", help="stream local session claims and clashes as JSON lines")
    commands.add_parser("project", help="emit canonical source bytes to stdout")
    plan = commands.add_parser("plan", help="plan validation using caller-supplied Cargo metadata")
    plan.add_argument("metadata", type=Path)
    plan.add_argument("--target", required=True)
    plan.add_argument("--toolchain", required=True)
    plan.add_argument("--feature", action="append", default=[])
    for name in ("edit", "merge", "restore", "reconcile"):
        sub = commands.add_parser(name)
        sub.add_argument("--expected", required=True)
        sub.add_argument("--apply", action="store_true", help="write the reviewed change")
        if name == "edit":
            sub.add_argument("op", choices=("integer", "rename"))
            for field in ("id", "before", "after"):
                sub.add_argument(field)
        elif name == "merge":
            sub.add_argument("plans", type=Path, help="JSON list of scoped agent proposals")
        elif name == "restore":
            sub.add_argument("revision")
        else:
            sub.add_argument("--source-sha256", required=True)
    args = cli.parse_args(argv)
    root = args.root
    try:
        if args.command == "session":
            from .channel import serve

            return serve(root, cargo=args.cargo)
        if args.command == "watch":
            from .live import watch

            storage.load(root)
            try:
                for board in watch(root):
                    print(json.dumps(board), flush=True)
            except KeyboardInterrupt:
                return 0
        elif args.command == "inspect":
            result = model.ingest(args.path.as_posix(), (root / args.path).read_bytes())
        elif args.command == "project":
            doc = json.loads((root / "program.json").read_bytes())
            sys.stdout.buffer.write(syntax.project(model.current(doc)))
            return 0
        elif args.command == "plan":
            doc = storage.load(root)
            state = storage.status(root)
            if state["drift"] or state["head"] != doc["head"]:
                raise ValueError("reconcile drift or retry at the current revision")
            metadata = json.loads(args.metadata.read_bytes())
            packages = [
                p["id"]
                for p in metadata["packages"]
                if Path(p["manifest_path"]).resolve() == (root / "Cargo.toml").resolve()
            ]
            if len(packages) != 1:
                raise ValueError("Cargo metadata must describe this crate")
            context = semantics.cargo_context(
                metadata, target=args.target, features=args.feature, toolchain=args.toolchain
            )
            contracts = json.loads((root / "contracts.json").read_bytes())
            record = doc["history"][doc["head"]]
            prior = doc["history"].get(record["parent"])
            nodes = record["tree"]["nodes"]
            changed = [k for k in nodes if not prior or prior["tree"]["nodes"].get(k) != nodes[k]]
            result = evidence.validation_plan(doc, context, packages[0], changed, contracts)
        elif args.command == "status":
            from .bridge import rust_definitions

            doc = storage.load(root)
            result = storage.status(root)
            tree = model.current(doc, result["head"])
            result["definitions"] = rust_definitions(tree)
            result["history"] = []
            key = doc["head"]
            while key:
                record = doc["history"][key]
                result["history"].append({"revision": key, "action": record["action"]})
                key = record["parent"]
            result["tokens"] = [
                {"id": i, "kind": n["kind"], "value": base64.b64decode(n["data"]).decode()}
                for i, n in tree["nodes"].items()
                if n["kind"] in ("identifier", "integer_literal") and "data" in n
            ]
        elif args.command == "reconcile":
            result = storage.reconcile(root, args.expected, args.source_sha256, apply=args.apply)
        else:
            doc = storage.load(root)
            if args.command == "restore":
                candidate = model.restore(doc, args.expected, args.revision)
            elif args.command == "merge":
                candidate = agents.apply_plan(
                    doc, args.expected, json.loads(args.plans.read_bytes())
                )
            else:
                operation = {k: getattr(args, k) for k in ("op", "id", "before", "after")}
                candidate = model.edit(doc, args.expected, [operation])
            result = storage.commit(root, args.expected, candidate, apply=args.apply)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1 if args.command == "status" and result["drift"] else 0
    except (ValueError, OSError, TypeError, LookupError, AttributeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
