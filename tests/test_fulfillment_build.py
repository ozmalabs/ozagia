from hashlib import sha256
from pathlib import Path

import pytest

from ozagia.eval import fulfillment_build
from ozagia.eval.fulfillment_build import (
    FAULTS,
    CONTRACT_FAULTS,
    CONTRACT_SEARCHES,
    RELEASE_CASE,
    RELEASE_FAULTS,
    RELEASE_SEARCHES,
    edit_evidence_overlap,
    exploration_after_pass,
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


def test_post_pass_exploration_counts_repeats_until_an_applied_edit():
    read = {'name': 'read', 'input': {'path': 'planner.py'}}
    search = {'name': 'glob', 'input': {'pattern': '*planner*'}}
    turns = [
        {'step': 1, 'tools': [{'name': 'edit', 'edit_receipt': {'applied': True}}, read]},
        {'step': 2, 'tools': [read, search, dict(read, is_error=True)]},
        {'step': 3, 'tools': [search, {'name': 'edit', 'edit_receipt': {'applied': True}}, read, search]},
    ]
    assert exploration_after_pass(turns, 1) == {
        'reads': 2, 'searches': 3, 'repeated_reads': 1, 'repeated_searches': 1,
    }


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
              'verification_receipt': {'tree_sha256': verification_digest(workspace), 'verified': True,
                                       'verifier_sha256': sha256((case / 'verify.py').read_bytes()).hexdigest()}}]

    def unexpected_check(*args):
        raise AssertionError('matching receipt should be reused')

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', unexpected_check)
    assert verified_progress(turns, workspace, case / 'reference', case / 'verify.py', tmp_path, **options) == {
        'step': 1, 'tokens_in': 10, 'tokens_out': 2, 'tool_calls': 3,
    }


def test_verification_feedback_is_bounded_and_deduplicated(tmp_path, monkeypatch):
    calls = []
    verifier = tmp_path / 'verify.py'
    verifier.touch()

    def check(root, verifier, log, timeout):
        calls.append((root, verifier, log.name, timeout))
        return {'verified': True, 'checks': {'test_workflow': 'ok'}, 'exit_code': 0, 'seconds': 1}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', check)
    root = tmp_path / 'workspace'
    root.mkdir()
    source = root / 'file.py'
    source.write_text('first')
    verify_batch = verification_feedback(root, verifier, tmp_path)
    initial = verify_batch(1, 30)
    assert initial['verified']
    assert verify_batch(2, 15) is None
    source.write_text('second')
    assert verify_batch(3, 0.1) is None
    assert verify_batch(4, 100)['tree_sha256'] != initial['tree_sha256']
    assert calls == [(root, verifier, 'verify-turn-1.log', 30), (root, verifier, 'verify-turn-4.log', 90)]


def test_restored_passing_receipt_is_redelivered_without_rerunning(tmp_path, monkeypatch):
    calls = []
    source = tmp_path / 'file.py'
    verifier = tmp_path / 'verify.py'
    verifier.touch()

    def check(root, verifier, log, timeout):
        passed = source.read_text() == 'fixed'
        calls.append(passed)
        return {'verified': passed, 'checks': {'workflow': 'ok' if passed else 'FAIL'},
                'exit_code': int(not passed), 'seconds': 1}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', check)
    verify_batch = verification_feedback(tmp_path, verifier, tmp_path)
    source.write_text('fixed')
    first = verify_batch(1, 30)
    source.write_text('regressed')
    assert not verify_batch(2, 30)['verified']
    source.write_text('fixed')
    restored = verify_batch(3, 0.1)
    assert restored == dict(first, cached=True, seconds=0)
    assert verify_batch(4, 30) is None
    assert calls == [True, False]


def test_changed_verifier_or_environment_requires_a_fresh_check(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    verifier = tmp_path / 'verify.py'
    verifier.write_text('# original')
    environment = 'first'
    calls = []

    def check(root, script, log, timeout):
        calls.append((script.read_text(), environment))
        return {'verified': True, 'checks': {'test_plan': 'ok'}, 'exit_code': 0, 'seconds': 1}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', check)
    observe = verification_feedback(workspace, verifier, tmp_path, environment_key=lambda: environment)
    first = observe(1, 30)
    verifier.write_text('# revised')
    revised = observe(2, 30)
    assert revised['tree_sha256'] == first['tree_sha256']
    assert revised['verifier_sha256'] != first['verifier_sha256']
    assert not revised['cached']
    environment = 'second'
    assert not observe(3, 30)['cached']
    assert calls == [('# original', 'first'), ('# revised', 'first'), ('# revised', 'second')]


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


@pytest.mark.parametrize('initialize_git', [False, True])
def test_spec_only_checkpoint_replays_successful_file_creation(tmp_path, monkeypatch, initialize_git):
    case = tmp_path / 'case'
    case.mkdir()
    (case / 'SPEC.md').write_text('Build the project.')
    verifier = case / 'verify.py'
    verifier.write_text('# verifier')
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    turns = [{
        'step': 1, 'tools': [
            {'name': 'write', 'input': {'path': 'pkg/entry.py', 'content': 'VALUE = 1\n'}},
            {'name': 'write', 'input': {'path': 'rejected.py', 'content': 'ignored'}, 'is_error': True},
        ],
    }]

    def verify_checkpoint(root, script, log):
        assert (root / '.git').is_dir() == initialize_git
        assert (root / 'SPEC.md').read_text() == 'Build the project.'
        assert (root / 'pkg/entry.py').read_text() == 'VALUE = 1\n'
        assert not (root / 'rejected.py').exists()
        return {'verified': True}

    monkeypatch.setattr('ozagia.eval.fulfillment_build.verify', verify_checkpoint)
    assert verified_progress(turns, workspace, None, verifier, tmp_path, initialize_git=initialize_git) == {
        'step': 1, 'tokens_in': 0, 'tokens_out': 0, 'tool_calls': 2,
    }


def test_failure_diagnostic_receipt_adds_only_bounded_failure_messages(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    verifier = tmp_path / 'verify.py'
    verifier.touch()

    def verify(root, script, log, *, timeout):
        log.write_text('  File "/verify.py", line 12\n    verifier_source()\n'
                       'AssertionError: expected 2\nAssertionError: expected 2\n'
                       f'ValueError: {"x" * 300}\nNameError: missing\nTypeError: omitted\n')
        return dict(verified=False, checks={'test_cli': 'FAIL'}, exit_code=1, seconds=0.1)

    monkeypatch.setattr(fulfillment_build, 'verify', verify)
    status = verification_feedback(workspace, verifier, tmp_path)(1, 10)
    detailed = verification_feedback(workspace, verifier, tmp_path, diagnostics=True)(1, 10)
    assert detailed.pop('failure_output') == ['AssertionError: expected 2',
                                               ('ValueError: ' + 'x' * 300)[:240], 'NameError: missing']
    assert detailed == status


def test_case_diagnostics_distinguish_subtests_with_the_same_assertion(tmp_path):
    log = tmp_path / 'verify.log'
    log.write_text(
        "FAIL: test_invalid (__main__.Acceptance.test_invalid) (rows='v,1,A,extra')\n"
        'AssertionError: 0 != 2 : \n'
        "FAIL: test_invalid (__main__.Acceptance.test_invalid) (rows='v,+1,A')\n"
        'AssertionError: 0 != 2 : \n'
    )
    assert fulfillment_build.failure_diagnostics(log) == ['AssertionError: 0 != 2 : ']
    assert fulfillment_build.failure_diagnostics(log, include_case=True) == [
        "test_invalid (rows='v,1,A,extra'): AssertionError: 0 != 2 : ",
        "test_invalid (rows='v,+1,A'): AssertionError: 0 != 2 : ",
    ]


def test_git_metadata_comparison_keeps_receipts_in_both_arms(tmp_path, monkeypatch):
    case = tmp_path / 'case'
    case.mkdir()
    (case / 'SPEC.md').write_text('Build the project.')
    (case / 'verify.py').write_text('# verifier')
    output = tmp_path / 'runs'
    calls = []

    def run(workspace, prompt, *, log_dir, verify_edit_batch, **options):
        assert callable(verify_edit_batch)
        calls.append(((workspace / '.git').is_dir(), prompt, options))
        log_dir.mkdir()
        (log_dir / 'transcript.jsonl').touch()
        return dict(final_text='', tool_calls=0, tools_by_name={}, tokens_in=0, tokens_out=0,
                    steps=0, wall_s=0, stopped='done', error=None)

    monkeypatch.setattr(fulfillment_build, 'run', run)
    monkeypatch.setattr(fulfillment_build, 'verify', lambda *args: {'verified': False, 'checks': {}})
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', '1')
    monkeypatch.setattr('sys.argv', ['fulfillment_build', str(output), '--case', str(case), '--live',
                                    '--verify-feedback', '--compare-git-metadata', '--repeats', '2'])
    fulfillment_build.main()

    assert [has_git for has_git, _, _ in calls] == [True, False, False, True]
    assert all(call[1:] == calls[0][1:] for call in calls)
