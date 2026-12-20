"""Line-oriented protocol for a local interactive session in a trusted pilot crate."""

import json
import os
from pathlib import Path
import subprocess
import sys

from . import sessions


def _cargo(root: Path) -> bool:
    # Cargo runs only after explicit opt-in. Keep stdout for protocol replies.
    result = subprocess.run(
        ["cargo", "test", "--offline", "--locked"],
        cwd=root,
        stdout=sys.stderr,
        env={**os.environ, "CARGO_TARGET_DIR": str(root / "target")},
    )
    return result.returncode == 0


def serve(root: Path, *, cargo: bool) -> int:
    with sessions.begin(root) as session:

        def reply(**fields):
            print(json.dumps({"session": session.id, "base": session.base, **fields}), flush=True)

        reply(ready=True)
        for line in sys.stdin:
            try:
                request = json.loads(line)
                action = request["action"]
                if action == "close":
                    break
                if action == "reserve":
                    reply(clashes=session.reserve(reads=request["reads"], writes=request["writes"]))
                elif action == "propose":
                    reply(clashes=session.propose(request["operations"], request.get("reads")))
                elif action == "clashes":
                    reply(clashes=session.clashes())
                elif action == "refresh":
                    reply(clashes=session.refresh(drop=request.get("drop")))
                elif action in ("validate", "publish"):
                    if not cargo:
                        raise ValueError("only trusted crates: restart with session --cargo")
                    if action == "validate":
                        reply(passed=session.validate(_cargo))
                    else:
                        if (
                            request.get("apply") is not True
                            or request.get("expected") != session.base
                        ):
                            raise ValueError(
                                "publish requires apply=true and the expected session base"
                            )
                        reply(published=session.publish(_cargo))
                        return 0
                else:
                    raise ValueError("unknown action")
            except (ValueError, OSError, TypeError, LookupError, AttributeError) as exc:
                reply(error=str(exc))
    return 0
