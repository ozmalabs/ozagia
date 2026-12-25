"""Two externally authored direct pushes after the Span squash. No PR evidence implied."""
from hashlib import sha256

from . import span_revision
from .local_authority import require

FIRST = 'be7bbd76e1f2249806bc0da628cc8191df223c17'
TIP = 'd4d96e3d52e7582a63d59f60fb29a8f584e0d2be'
TREE = 'eaa91eb21c824486fc3de4de30861e894ee8f026'
ARCHIVE = '402918ef4e4eb927506e8368a91a1d62918ed72611b932eb355c32ede0258fb3'


def verify(git,root,row):
    require(row==[TIP,FIRST,TREE])
    require(git(root,'show','-s','--format=%H %P %T',FIRST).decode().split()==
            [FIRST,span_revision.MERGED,'be39e8b8d520d1a0484a81acc862ed8a41317745'])
    paths = git(root,'diff','--no-renames','--name-only','-z',span_revision.MERGED,TIP)
    require(sha256(paths).hexdigest()=='3037adea423db2a4826f1038f668709706accc2072d3b0b2cd9733b954c39668')
    return ARCHIVE
