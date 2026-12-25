import pytest
from ozagia.integrations.ozma.delivery_notice import hint


@pytest.mark.parametrize('fault',['none','id','head_sha','head_branch','workflow_id','status','run_attempt','head_repository'])
def test_minimal_notice_is_not_evidence(fault):
    plan = dict(repository='ozmalabs/ozagia', revision='head', branch='dev/test', workflow_id=418823229,
                attempt=1, run_id=35, event='pull_request')
    repo = dict(full_name=plan['repository'], owner='omitted')
    run = dict(id=35, repository=repo, head_repository=repo, status='completed', head_sha='head',
               head_branch='dev/test', workflow_id=418823229, event='pull_request', run_attempt=1,
               conclusion='failure', actor='omitted')
    if fault=='none':
        row = hint(plan,run)
        assert row['action']=='completed' and 'omitted' not in str(row) and 'conclusion' not in row['workflow_run']
    else:
        run[fault] = dict(full_name='other') if fault=='head_repository' else 'changed'
        with pytest.raises(PermissionError):
            hint(plan,run)
