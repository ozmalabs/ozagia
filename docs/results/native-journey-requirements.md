# User journeys as project requirements

In `ozagia-workspace --demo --section projects` open **Publish approved instructions → User journey · Publish searchable instructions**. Select a state, inspect its outgoing transitions and follow any branch. Back returns to the graph and then to the task. The terminal exposes the same navigation with `--terminal`.

![A journey from draft to review, indexing, withdrawal or failure](../ui/preview/native-journey.png)

`user_journey.v1` is a directed graph. **User means any actor interacting with the system.** An entire journey can be machine-to-machine. Actors have stable IDs, open-ended kinds (for example `agent`, `human`, `service`, `device`, `scheduler` or `organization`) and a role in this requirement. A role confers no runtime authority. One actor can initiate the journey and another can perform the next transition.

* Each state has an ID, a label and an outcome: `step`, `success`, `failure` or `cancel`. The entry is a step. All states must be reachable and have a path to an outcome. Outcomes have no outgoing edges. At least one successful outcome is required.
* A transition has a stable ID, source, target, actor reference, action and observable expectation. Multiple actions may connect the same pair of states. Cycles allow retries and rework. A journey is not a task dependency DAG. A path to an exit does not guarantee eventual termination.
* The canonical graph revision covers actor definitions, states, transitions, expectations and entry, independent of list order. The journal event `project_work.journey_defined` pins it to project, link, intent revision and work item. The latest definition per journey ID on that item is projected. The demo seeds one example. Local project inspection is read-only. There is no production editor or migration of existing requirements.
* The [graph model](../../src/ozagia/core/journeys.py) checks bounded lists of contiguous edge IDs against the exact revision. `coverage` returns visited and missing states and edges and the outcome reached by each route. This measures structural coverage only. It cannot prove the expected results, actor identities or permission decisions. No CI job or project acceptance is triggered.

An agent submits a draft, a reviewer can request changes or approve, and a service indexes the result. A withdrawal or indexing failure ends a separate branch. Tests also replace the reviewer with a device to exercise a journey with no human actors. The model allows 32 actor definitions, 64 states, 128 transitions and 256 routes of up to 256 transitions each.

For future verification, record the graph revision, ordered transition IDs, actual principals, observed outcomes, candidate identity and evidence references separately. Checks for actor authorization, negative branches, timing and side effects must be explicit. Full edge coverage can still omit meaningful combinations and must never grant approval by itself.
