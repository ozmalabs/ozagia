"""Prepare the reviewed external B4 test from a private offline Cargo cache."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tomllib

from .local_authority import require

FILES = (
    'portfolio-queue/Cargo.toml',
    'portfolio-queue/src/bin/ozagia-streams.rs',
    'portfolio-queue/src/lib.rs',
    'portfolio-queue/src/main.rs',
    'portfolio-queue/src/streams.rs',
    'route-policy/Cargo.lock',
    'route-policy/Cargo.toml',
    'route-policy/src/lib.rs',
    'route-policy/src/main.rs',
    'route-policy/src/portfolio_preview.rs',
)
PIN = '3690dc6ea4aa0d5aa2cb3df280326e3d583a0577fcb0da9b5c92611111c2f508'
INDEX = 'index.crates.io-1949cf8c6b5b557f'

def read(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size <= 8388608)
    return path.read_bytes()

def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as out:
        out.write(raw)

def prepare(manifest, folder, guard):
    manifest = Path(manifest).absolute()
    source = manifest.parent.parent
    require(manifest == source/'route-policy/Cargo.toml')
    dest = folder/'external'
    home = folder/'cargo-home'
    def check():
        guard()
        require(not any(os.path.lexists(d/n) for d in (source,manifest.parent,source/'portfolio-queue',source.parent.parent) for n in ('STOP','PAUSE')))
        contents = {name:read(source/name) for name in FILES}
        require(sha256(b''.join(name.encode()+b'\0'+sha256(raw).digest() for name,raw in contents.items())).hexdigest()==PIN)
        return contents

    contents = check()
    for name, raw in contents.items():
        write(dest/name, raw)
    registry = Path.home()/'.cargo/registry'
    cache = home/'registry'
    index = Path('index')/INDEX
    write(cache/index/'config.json',b'{"dl":"https://static.crates.io/crates","api":"https://crates.io"}')
    for package in tomllib.loads(contents['route-policy/Cargo.lock'].decode())['package']:
        if 'source' not in package:
            continue
        name = package['name']
        archive = Path('cache')/INDEX/(name+'-'+package['version']+'.crate')
        data = read(registry/archive)
        require(sha256(data).hexdigest()==package['checksum'])
        write(cache/archive,data)
        prefix = Path('3')/name[0] if len(name)==3 else Path(name[:2])/name[2:4]
        entry = index/'.cache'/prefix/name
        write(cache/entry,read(registry/entry))
    cargo = Path(subprocess.check_output(['rustup','which','--toolchain','stable','cargo'],text=True,timeout=10).strip())
    require(cargo.is_absolute() and cargo.name=='cargo' and cargo.is_file() and cargo.with_name('rustc').is_file())
    def recheck():
        require(check()==contents and all(read(dest/name)==raw for name,raw in contents.items()))
    recheck()
    return dict(PATH=str(cargo.parent)+':/usr/bin:/bin', CARGO_HOME=str(home),
                OZAGIA_MR1_MANIFEST=str(dest/'route-policy/Cargo.toml')),recheck
