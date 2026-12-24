import pytest
from ozagia.integrations.ozma.delivery_submission import changes


@pytest.mark.parametrize('extra', ['.github/workflows/ci.yml', 'REPO_SHAPE.md', '../tests/test_x.py',
                                   'tests/test_x.py\n', 'src/ozagia/core/memory.py', 'docs/other.md'])
def test_proposal_rejects_unrelated_changes(extra):
    paths = ['REPO_SHAPE.md', 'tests/test_delivery_submission.py', 'docs/ozma_delivery.md',
             'src/ozagia/integrations/ozma/delivery_submission.py']
    assert changes(paths) == sorted(paths)
    with pytest.raises(PermissionError):
        changes(paths + [extra])
    with pytest.raises(PermissionError):
        changes(paths[1:])
