"""Reviewed SDK Span squash and its changed provider projection."""
from hashlib import sha256
from .local_authority import require
from .stream_ci import JSON_MERGED

HEAD = '237a877eadee9b0a2d86981b875c8ea6ef1f5a2a'
MERGED = '3d1fc269b2361c9c6b358d0385707282c3c2cc27'
TREE = 'f9df3be22ebdd826d948f229d55f0f84fbcc9e57'
ARCHIVE = 'd653dab96eaebe5987f0f84ef745cf4aeec59bb19c69a6c34ced54d5c30226d5'


def verify(git,root,row):
    require(row==[MERGED,JSON_MERGED,TREE])
    paths = git(root,'diff','--no-renames','--name-only','-z',JSON_MERGED,MERGED)
    require(sha256(paths).hexdigest()=='1178d548efc50b70ece731d78abecaee01e34f3d298e71e8552921d9542d36cd')
    return ARCHIVE
