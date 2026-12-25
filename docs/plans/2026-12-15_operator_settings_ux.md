# Operator settings redesign

The hosted acceptance test is whether an operator can tell what a run will
use, provision a permitted model, switch to it, and predict what happens after
restart. Use the original empty-catalog case as a fixture: connected agent,
backend-selected model and no model catalog. Confirm live settings separately.
The [settings page](../../web/src/routes/Settings.svelte) puts the browser
timeout under Personal. System and Inference links depend on the session.
See [web settings](2026-12-15_web_settings.md) for scope and restart behavior.

## Original design criteria

1. Put **Inference** under **System**. Lead with the current and restart
   selections, agent readiness, and the next available action. Keep release
   and revision identifiers in diagnostics. Keep old settings URLs working.
2. Give an empty catalog a usable setup flow: prepare a catalog with the
   existing backend choice and an explicit provider/model ID, then show the
   service arguments to install it. The host stays the source of truth for
   the catalog and restart choice. Separate temporary switches from host
   changes and preserve reviewed switching and rollback.
3. Show model selection at run start and follow-up, in requests, and on run
   history where recorded. Put browser-only timeout defaults under Personal.
   Keep access and approval policy on the project and link to it from Runs.
4. Verify the empty, configured, and blocked states, the existing reviewed
   switch/rollback flow, and the served build. Host deployment can preserve
   the backend default without inventing a permitted provider/model ID.

Follow-up: if catalog editing must be browser-native, add a reviewed write
path for an explicitly browser-managed catalog, with durable change history.
Host-managed catalogs and provider credentials retain their deployment owner.

## Verification

The Firefox fixtures cover preparing and downloading the first catalog,
using the personal timeout when starting a run, and switching and rolling
back with fresh sign-in while the startup selection stays fixed. The hosted
agent and console were restarted with the existing backend default. No
alternate model was provisioned because no approved model ID was specified.

## OpenCode integration

The hosted inference page uses the agent's OpenCode executable and the V2
model and config APIs to report the default, configured compaction model, and
selectable chat models. Only model IDs and display names leave the integration.
The V2 configuration PATCH does not support changing the root model.

Start the hosted agent with `serve --manage-opencode-model` to opt in to a
reviewed, persistent Ozagia-only model assignments for planning, review, and
workers. Each role can follow the OpenCode default independently. Assignments
use OpenCode's `--model` integration at the corresponding call sites and are
bound to run approvals. Compaction is configured independently by OpenCode.
Existing host-managed profile catalogs retain their launch and switch behavior.
