import pytest
from ozagia.integrations.ozma.overview_verifier import CASES, verify_report


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "missing",
        "duplicate",
        "other",
        "skip",
        "error",
        "exit",
        "malformed",
        "unexpected_pass",
    ],
)
@pytest.mark.parametrize("baseline", [True, False])
def test_exact_overview_results(fault, baseline):
    cases = list(CASES)
    if fault == "missing":
        cases.pop()
    if fault == "duplicate":
        cases[1] = cases[0]
    body = '<failure message="assert False is True">stable_same</failure>' if baseline else ""
    if fault == "other":
        body = '<failure message="assert False is True">different</failure>'
    if fault == "skip":
        body = "<skipped/>"
    if fault == "error":
        body = "<error/>"
    if fault == "unexpected_pass":
        body = "" if baseline else "<failure/>"
    raw = (
        "<testsuite>"
        + "".join(f'<testcase name="{case}">{body}</testcase>' for case in cases)
        + "</testsuite>"
    )
    if fault == "malformed":
        raw = raw[:-1]
    code = int(baseline) if fault != "exit" else 2
    if fault == "none":
        verify_report(raw.encode(), code, baseline)
    else:
        with pytest.raises((PermissionError, ValueError)):
            verify_report(raw.encode(), code, baseline)

@pytest.mark.parametrize('fault', ['none','tree','extra','parent','mode','product','rollback','paused'])
def test_repair_readback(tmp_path, monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import migration_delivery
    from ozagia.integrations.ozma.overview_verifier import compare_repair, TARGET

    base, tip, tree = 'a'*40, 'b'*40, 'c'*40
    preview = dict(revision=base,status='review_required',attempts=1,file=TARGET,
                   base=sha256(b'before').hexdigest(),product=sha256(b'after').hexdigest())
    checked = dict(status='verified',rollback='failed' if fault=='rollback' else 'restored',
                   cases=list(CASES),baseline_failures=2,candidate_passes=2,
                   product=preview['product'],candidate_tree=tree)
    def git(root,cmd,*args):
        if cmd=='diff':
            return TARGET.encode()+b'\0'+(b'other\0' if fault=='extra' else b'')
        if cmd=='ls-tree':
            return b'120000 blob ' if fault=='mode' else b'100644 blob '
        if args[0]=='-s':
            return ' '.join([tip,tip if fault=='parent' else base,tip if fault=='tree' else tree]).encode()
        return b'before' if args[0].startswith(base) or fault=='product' else b'after'
    monkeypatch.setattr(migration_delivery,'original',git)
    def guard():
        if fault=='paused':
            raise PermissionError()
    if fault=='none':
        assert compare_repair(tmp_path,base,preview,checked,tip,guard)['status']=='matched'
    else:
        with pytest.raises(PermissionError):
            compare_repair(tmp_path,base,preview,checked,tip,guard)
