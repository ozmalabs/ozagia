from ozagia.core.intent_policy import (
    Intent, IntentRule, Provenance, resolve_policy, resolve_proposals, settings_diff,
)


def rule(key, value, kind="mandatory", source="user", scope="project"):
    return IntentRule(key, value, kind, Provenance("explicit", source, 1), scope)


def test_mandatory_conflict_blocks_without_weakening():
    policy = resolve_policy([rule("locality", "host_only"), rule("locality", "remote_allowed", source="project_owner")])
    assert policy.blocked
    assert policy.conflicts[0].key == "locality"
    assert policy.get("locality") is None


def test_preference_precedence_and_provenance():
    policy = resolve_policy([rule("speed", "slow", "preference", "host", "host"), rule("speed", "fast", "preference", "user")])
    assert policy.get("speed").value == "fast"
    assert policy.get("speed").provenance[0].source == "user"


def test_equal_scope_preference_tie_is_not_order_dependent():
    policy = resolve_policy([rule("speed", "fast", "preference"), rule("speed", "cheap", "preference", "other")])
    assert policy.blocked


def test_structured_and_confirmed_conversational_proposals_match():
    rules = (rule("locality", "host_only"), rule("apply", "fresh_user_approval"))
    left, right = resolve_proposals(Intent(1, "project", rules), Intent(1, "project", rules))
    assert left == right


def test_ambiguous_or_unconfirmed_conversation_rejected():
    intent = Intent(1, "project", (rule("locality", "host_only"),), unresolved=("scope",))
    try:
        resolve_proposals(Intent(1, "project", intent.rules), intent)
    except ValueError:
        pass
    else:
        raise AssertionError("ambiguity must be confirmed first")


def test_settings_diff_is_sorted_preview_only_and_marks_unknown_keys():
    diff = settings_diff({"models.fallback": "", "models.local_only": False}, {"models.local_only": True, "oops": 1})
    assert [(c.key, c.before, c.after) for c in diff.changes] == [("models.local_only", False, True)]
    assert diff.stale_keys == ("oops",)
    assert diff.changes[0].activation == "after authorized apply and read-back"
