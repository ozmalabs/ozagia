# R7: representative user sessions script

R7's usability acceptance uses real sessions with real people on
`https://ozagia.hrdwrbob.net`. This script keeps those sessions comparable.
Run it with the owner first, then with anyone else who will use the site.

## Setup (before each session)

- **Account.** The participant signs in with their own Authentik account. If
  this is their first visit, the "no access yet" page shows their account ID;
  the owner grants them with `ozagia access grant`.
- **Roles.** Owner sessions use the owner. For a second person, grant the role
  they will really have (contributor or approver) and accept the team offer
  that `grant` makes.
- **Material.**
  - one goal with a pending gate;
  - one goal with a failed attempt;
  - one investigation linked to a goal, with at least one open contradiction;
  - a goal with an overly broad outcome to revise, and a separate practice
    gate that requires fresh sign-in. Use disposable work for both;
  - a quiet moment on the agent service (no active run).
- **Recording.** Screen recording is optional. Notes go in the template at
  the end. Ask the participant to think aloud. The facilitator does not help
  unless the participant has been stuck for two minutes.

## Tasks

Time each task from the moment it is read out. "Done" means the participant
says so and the outcome is visible.

| # | Task (read aloud) | Success looks like | Measures |
|---|---|---|---|
| 1 | "Without clicking anything yet: what needs you, and why?" | They name the top inbox items and their reasons from Needs you alone. | Correct items named; seconds to answer |
| 2 | "Decide the waiting gate." | They open the decision dialog from the inbox and read the binding and level. They record the decision. They can say what they approved. | Done; wrong turns; the assurance step understood |
| 3 | "Find out why the failed work failed, and what you'd do next." | They reach the attempt and its outcome through the goal page and the inspector. | Done; time |
| 4 | "Start a run asking the agents to look at <a small real task>, then stop it." | They start from the Runs page, confirm, watch live output and cancel it. | Done; cost and authority note noticed (ask afterwards) |
| 5 | "This goal has research behind it. Find a claim that is contradicted and show where the contradicting evidence comes from." | Investigate tab or Research section, then claim, source and evidence in the inspector, without typing an ID. | Done; time; IDs typed (should be 0) |
| 6 | "Snooze the contradiction until tomorrow, and confirm it's gone from Needs you." | Snooze from the inbox. | Done |
| 7 | "Make decisions on this project need a fresh sign-in." | They change the gate policy on the project page and do the fresh sign-in. | Done; whether the required level made sense |
| 8 (owner) | "Add a security key and use it for the next decision." | Security keys page; a Physical approval works. | Done; authenticator used |
| 9 (second person) | "Ask for a run; owner, approve it." | Team mode: the request appears in the approver's inbox, is approved, and starts. | Done for both people |
| 10 | "Come back after a break: what changed since you were last here?" | They use "Since you were last here" on a goal, or the inbox. | Correct summary |
| 11 | "This practice goal covers the whole release. Narrow it to the API documentation." | They revise the goal and explain the scope they are about to record and which open work would become stale. | Done; time; misleading labels; barriers |
| 12 | "Draft a decision for the practice gate. After signing in again, pick up where you left off." | After fresh sign-in, they find the restored draft, verify the choice and reason, and explicitly record it once. | Done; time; draft fields retained; barriers |

## After the tasks (5 minutes)

- What was the first thing you looked at? Was it the right thing?
- Was anything urgent that shouldn't be, or quiet that should have been loud?
- Did any step feel like an extra step? Which one?
- What would you do in the terminal UI instead, and why?
- The System Usability Scale (10 items), scored afterwards.

## Notes template

```
Session: <date> <participant role> <device/browser> <theme>
Task | done (y/n/partial) | time | wrong turns | quotes / observations
1    |
...
SUS score:
Top three problems (severity: blocks / slows / annoys):
```

Results go in `docs/results/<date>_r7_user_sessions.md`. Each problem is
filed as a goal on the `ozagia` project with the session notes as evidence.
