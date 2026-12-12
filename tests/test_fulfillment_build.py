from pathlib import Path

from ozagia.eval.fulfillment_build import (
    FAULTS,
    CONTRACT_FAULTS,
    CONTRACT_SEARCHES,
    RELEASE_CASE,
    RELEASE_FAULTS,
    RELEASE_SEARCHES,
    edit_evidence_overlap,
    initial_search_evidence,
    prepare_repair,
    tool_evidence,
    verification_digest,
    verification_feedback,
    verified_progress,
)
from ozagia.harness.search_fulfillment import transaction_edit


def test_prepared_repair_keeps_the_reference_unchanged(tmp_path):
    reference = (Path(__file__).resolve().parents[1]
                 / 'evaluation/reference_build/workboard-v1/reference')
    first = tmp_path / 'first'
    second = tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    prepare_repair(first, reference)
    prepare_repair(second, reference)
    for filename, replacements in FAULTS.items():
        original = (reference / 'workboard' / filename).read_text()
        expected = original
        for old, new in replacements:
            assert original.count(old) == 1
            expected = expected.replace(old, new)
        assert (first / 'workboard' / filename).read_text() == expected
        assert (second / 'workboard' / filename).read_text() == expected
        assert (reference / 'workboard' / filename).read_text() == original


def test_fulfillment_exposure_does_not_count_an_earlier_read():
    tools = [{'name': 'read'}, {'name': 'grep'}, {'name': 'grep', 'fulfilled_search': True}, {'name': 'read'}]
    assert tool_evidence(tools) == {'fulfilled_searches': 1, 'reads_after_first_fulfillment': 1,
                                    'suppressed_fulfillment': 0}


def test_edit_overlap_is_scoped_to_path_and_existing_evidence(tmp_path):
    root = tmp_path.resolve()
    tools = [
        {'name': 'grep', 'fulfilled_search': True,
         'output': 'Found 1 matches\n\n[ozagia] Source evidence: a.py, complete file\n'
                   '1: def f():\n2:     return 1'},
        {'name': 'edit', 'is_error': True, 'input': {'path': 'a.py', 'oldString': 'return 1'}},
        {'name': 'edit', 'input': {'path': 'b.py', 'oldString': 'return 1'}},
        {'name': 'edit', 'input': {'path': str(root / 'a.py'), 'oldString': 'def f():\n    return 1'}},
        {'name': 'edit', 'input': {'path': 'a.py', 'oldString': 'return 1'}},
    ]
    assert edit_evidence_overlap(tools, root) == 1


def test_fixed_search_keeps_the_same_base_evidence_for_both_arms(tmp_path):
    reference = (Path(__file__).resolve().parents[1] / 'evaluation/reference_build/workboard-v1/reference')
    prepare_repair(tmp_path, reference)
    ordinary = initial_search_evidence(tmp_path, fulfill=False)
    enriched = initial_search_evidence(tmp_path, fulfill=True)
    assert len(ordinary) == len(enriched) == 3
    for baseline, treatment in zip(ordinary, enriched, strict=True):
        assert baseline['query'] == treatment['query']
        assert treatment['output'].startswith(baseline['output'] + '\n\n[ozagia] Source evidence: ')


def test_contract_profile_surfaces_its_three_fault_sites(tmp_path):
    reference = Path(__file__).resolve().parents[1] / 'evaluation/reference_build/workboard-v1/reference'
    prepare_repair(tmp_path, reference, faults=CONTRACT_FAULTS)
    evidence = initial_search_evidence(tmp_path, fulfill=True, searches=CONTRACT_SEARCHES)
    for row, operand in zip(evidence, ('isinstance(priority, int)',
                                       "key=lambda row: row['id']", "'not_found': 400"), strict=True):
        assert row['fulfilled_search']
        assert operand in row['output'].split('[ozagia] Source evidence: ', 1)[1]


def test_release_checkpoint_reuses_receipt_for_exact_replayed_tree(tmp_path, monkeypatch):
    case = Path(__file__).resolve().parents[1] / RELEASE_CASE
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'SPEC.md').write_bytes((case / 'SPEC.md').read_bytes())
    options = {'faults': RELEASE_FAULTS, 'package': 'releaseplan'}
    prepare_repair(workspace, case / 'reference', **options)
    assert len(initial_search_evidence(workspace, fulfill=True, searches=RELEASE_SEARCHES)) == 3
    tools = []
    for filename, replacements in RELEASE_FAULTS.items():
        for correct, faulty in replacements:
            args = {'path': str(workspace / 'releaseplan' / filename), 'oldString': faulty, 'newString': correct}
            result = transaction_edit(workspace, args)
            assert not result['is_error']
            tools.append({'input': args, 'edit_receipt': {'applied': True}})
    turns = [{'step': 1, 'tools': tools, 'usage': {'prompt_tokens': 10, 'completion_tokens': 2},
              'verification_receipt': {'tree_sha256': verification_digest(workspace), 'verified': True}}]

    def unexpected_check(*args):
        raise AssertionError('matching receipt should be reused')

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', unexpected_check)
    assert verified_progress(turns, workspace, case / 'reference', case / 'verify.py', tmp_path, **options) == {
        'step': 1, 'tokens_in': 10, 'tokens_out': 2, 'tool_calls': 3,
    }


def test_verification_feedback_is_bounded_and_deduplicated(tmp_path, monkeypatch):
    calls = []

    def check(root, verifier, log, timeout):
        calls.append((root, verifier, log.name, timeout))
        return {'verified': True, 'checks': {'test_workflow': 'ok'}, 'exit_code': 0, 'seconds': 1}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', check)
    root = tmp_path / 'workspace'
    root.mkdir()
    source = root / 'file.py'
    source.write_text('first')
    verify_batch = verification_feedback(root, 'verifier', tmp_path)
    initial = verify_batch(1, 30)
    assert initial['verified']
    assert verify_batch(2, 15) is None
    source.write_text('second')
    assert verify_batch(3, 0.1) is None
    assert verify_batch(4, 100)['tree_sha256'] != initial['tree_sha256']
    assert calls == [(root, 'verifier', 'verify-turn-1.log', 30), (root, 'verifier', 'verify-turn-4.log', 90)]


def test_restored_passing_receipt_is_redelivered_without_rerunning(tmp_path, monkeypatch):
    calls = []
    source = tmp_path / 'file.py'

    def check(root, verifier, log, timeout):
        passed = source.read_text() == 'fixed'
        calls.append(passed)
        return {'verified': passed, 'checks': {'workflow': 'ok' if passed else 'FAIL'},
                'exit_code': int(not passed), 'seconds': 1}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', check)
    verify_batch = verification_feedback(tmp_path, 'verifier', tmp_path)
    source.write_text('fixed')
    first = verify_batch(1, 30)
    source.write_text('regressed')
    assert not verify_batch(2, 30)['verified']
    source.write_text('fixed')
    restored = verify_batch(3, 0.1)
    assert restored == dict(first, cached=True, seconds=0)
    assert verify_batch(4, 30) is None
    assert calls == [True, False]


def test_receipt_digest_tracks_mode_and_symlink_target(tmp_path):
    source = tmp_path / 'source.py'
    source.write_text('pass\n')
    alias = tmp_path / 'alias.py'
    alias.symlink_to('source.py')
    initial = verification_digest(tmp_path)
    source.chmod(0o700)
    assert verification_digest(tmp_path) != initial
    source.chmod(0o644)
    initial = verification_digest(tmp_path)
    alias.unlink()
    alias.symlink_to('another.py')
    assert verification_digest(tmp_path) != initial
