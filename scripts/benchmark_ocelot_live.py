"""Nine bounded, tool-free change proposals. Only synthetic data reaches the model."""

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
import uuid

from ozagia.integrations.ozma.ocelot import ENGINE, sdk

MODEL = "9router/cx/gpt-6-luna"


def fixture(domain, mode):
    texts, rels = {
        "software": (
            [
                "TIMEOUT = 1800",
                "assert expires() == 1800",
                "assert refresh() == 1800",
                "assert expires() == 1800",
            ],
            ["imports", "tests_module", "imports"],
        ),
        "document": (
            [
                "Retention: 1800 days",
                "Archive is kept for 1800 days",
                "Backup is kept for 1800 days",
                "Archive is kept for 1800 days",
            ],
            ["documents", "depends_on", "documents"],
        ),
        "cross": (
            [
                "Maximum session age: 1800 seconds",
                "ttl = 1800",
                "Refresh period: 1800 seconds",
                "assert expiry() == 1800",
            ],
            ["implements", "documents", "verifies"],
        ),
    }[domain]
    values = dict(zip("abcd", texts))
    edges = [["b", rels[0], "a"], ["d", rels[2], "b"], ["c", rels[1], "e"]]
    values["e"] = "Independent policy: 1800"
    nodes = [dict(id=k, kind="Resource", revision=sdk.digest(v)) for k, v in values.items()]
    graph = sdk.request(nodes, edges, ["a"])
    data = {"texts": values}
    if mode != "text":
        data["edges"] = edges
    if mode == "ocelot":
        data["findings"] = sdk.assess(ENGINE, graph)["findings"]
    prompt = (
        "Replace 1800 with 900 in a and every direct or transitive dependent only. "
        "An edge [x,relation,y] indicates x depends on y. Leave independent records unchanged. "
        "Reply only with a JSON object mapping changed IDs to complete new texts. No markdown. "
        + json.dumps(data)
    )
    return prompt, {k: values[k].replace("1800", "900") for k in "abd"}


def run(case):
    directory, domain, mode = case
    path = directory / (domain + "-" + mode)
    path.mkdir()
    prompt, expected = fixture(domain, mode)
    cmd = [
        "timeout",
        "120",
        "omp",
        "--model",
        MODEL,
        "--no-session",
        "--no-title",
        "--no-prewalk",
        "--no-tools",
        "--thinking",
        "medium",
        "--max-time",
        "115",
        "--mode",
        "json",
        "-p",
        prompt,
    ]
    name = "ozbench" + uuid.uuid4().hex[:10]
    start = time.monotonic()
    subprocess.run(
        [
            "tmux",
            "new-session",
            "-d",
            "-c",
            str(path),
            "-s",
            name,
            "bash",
            "-c",
            f"{shlex.join(cmd)} > events.jsonl 2> stderr; echo $? > exit; tmux wait-for -S {name}",
        ],
        check=True,
    )
    subprocess.run(["tmux", "wait-for", name], check=True, timeout=130)
    result = dict(
        domain=domain,
        mode=mode,
        model=MODEL,
        prompt_bytes=len(prompt.encode()),
        seconds=round(time.monotonic() - start, 3),
        exit=int((path / "exit").read_text()),
        correct=False,
    )
    for line in (path / "events.jsonl").read_text().splitlines():
        try:
            event = json.loads(line)
            message = event.get("message", {})
            if message.get("role") != "assistant" or event.get("type") != "message_end":
                continue
            result["usage"] = message.get("usage")
            text = "".join(
                x.get("text", "") for x in message["content"] if x.get("type") == "text"
            ).strip()
            result["correct"] = (
                json.loads(text.removeprefix("```json").removesuffix("```")) == expected
                and result["exit"] == 0
            )
        except (ValueError, KeyError, TypeError):
            continue
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true")
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    if not args.live or os.getenv("OZAGIA_EVAL_LIVE") != "1":
        p.error("requires operator approval, --live and OZAGIA_EVAL_LIVE=1")
    root = args.directory.resolve()
    root.mkdir(mode=0o700)
    cases = [
        (root, d, m) for d in ("software", "document", "cross") for m in ("text", "graph", "ocelot")
    ]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for row in pool.map(run, cases):
            print(json.dumps(row), flush=True)
