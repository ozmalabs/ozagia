"""Offline comparison of lexical lookup, graph adjacency and Ocelot witness retrieval."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from statistics import median

from ozagia.core.memory import DevMemory, build_index
from ozagia.integrations.ozma.ocelot import ENGINE, investigate, project, sdk


def qualify():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "tests").mkdir()
        (root / "docs/features").mkdir(parents=True)
        (root / "tests/policy.py").write_text("def expiry(): return 1800\n")
        (root / "tests/session.py").write_text("from tests.policy import expiry\n")
        (root / "tests/client.py").write_text("from tests.session import expiry\n")
        (root / "docs/features/manual.md").write_text("# Manual\nSee `tests/session.py`.\n")
        dump = root / ".ozagia/graph.json"
        build_index(root, dump, include_git=False, include_docs="all")
        mem = DevMemory(dump, root=root)
        target = "tests/policy.py"
        graph, _, clipped = project(mem, [mem._file_node(target)])
        assert not clipped
        expected = {"file:tests/session.py", "file:tests/client.py", "doc:docs/features/manual.md"}

        def search():
            return [mem.key_of(h["id"]) for h in mem.search(target, limit=12)]

        def adjacency():
            return [a for a, _, b in graph["edges"] if b in graph["focus"]]

        def inference():
            return sdk.assess(ENGINE, graph)["findings"]

        stats = {}
        for name, operation in [("search", search), ("one_hop", adjacency), ("ocelot", inference)]:
            samples = []
            for _ in range(21):
                start = perf_counter_ns()
                rows = operation()
                samples.append(perf_counter_ns() - start)
            ids = {r["subject"] if isinstance(r, dict) else r for r in rows}
            stats[name] = {
                "expected_found": sorted(expected & ids),
                "bytes": len(sdk.encode(rows)),
                "first_us": samples[0] / 1000,
                "median_warm_us": median(samples[1:]) / 1000,
            }
        assert expected <= ids, stats
        # An explicit policy clause and configuration; the text itself supplies no numeric facts.
        graph["nodes"].extend(
            [
                dict(id="clause", kind="Requirement", maximum=900, unit="s", revision="1"),
                dict(id="setting", kind="Config", value=1800, unit="s", revision="1"),
            ]
        )
        graph["edges"].extend(
            [
                ["setting", "constrained_by", "clause"],
                ["file:tests/policy.py", "consumes", "setting"],
                ["doc:docs/features/manual.md", "documents", "clause"],
            ]
        )
        graph.update(focus=["clause"], depth=4)
        before = investigate(root, "qualification", graph)
        assert any(f["kind"] == "contradiction" for f in before["result"]["findings"])
        graph["nodes"][-1].update(value=900, revision="2")
        after = investigate(root, "qualification", graph, expected=before["point"])
        assert any(f["kind"] == "within_bound" for f in after["result"]["findings"])
        stats["reassessment"] = {
            "retired": len(after["superseded"]),
            "retained": len(set(before["points"]) & set(after["points"])),
        }
        assert all(stats["reassessment"].values())
        print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    qualify()
