import json
import subprocess

import pytest

from ozagia.integrations.ozma import sdk_schema_readers as readers


@pytest.mark.parametrize('fault', ['none','stop','pause','missing','tree','fixture','boundary','count','drift'])
def test_schema_inventory(tmp_path, monkeypatch, fault):
    revisions = ['86be6a6230b714756cad06b2cd337ea3f339c535', '5a99252da31e8d0be9aaa2a19b164635be9a4349',
                 '549db9beb5949d2d99e502ddca838de88d7c43fd', 'b6c086014c71d6d183381749c836c2e8e59150be',
                 readers.CURRENT, readers.TIP]
    fixture = dict(historical_revisions=revisions[:2],downstream_pin=revisions[2],current_revision=revisions[3],
                   schemas={name:dict(path=name,fixture={}) for name in readers.READERS})

    def git(root, command, *args):
        if command == 'rev-parse':
            return b'wrong' if fault=='fixture' else readers.FIXTURE.encode()
        if command == 'ls-tree':
            if fault=='missing':
                raise subprocess.CalledProcessError(128, 'git')
            name = args[-1]
            blob = readers.MATRIX[revisions.index(args[1])][readers.READERS.index(name)]
            if fault=='tree':
                return b''
            return f'100644 blob {blob}\t{name}\0'.encode() if blob else b''
        assert command=='cat-file'
        return json.dumps(fixture if args[-1]==readers.FIXTURE else {}).encode()

    if fault in ('stop','pause'):
        (tmp_path/fault.upper()).touch()
    results = ['accepted']*15
    if fault!='boundary':
        results[2]='residual rejected'
    if fault=='count':
        results.pop()
    monkeypatch.setattr(readers, 'original', git)
    monkeypatch.setattr(readers, 'stage', lambda *a: None)
    monkeypatch.setattr(readers.subprocess, 'check_output', lambda *a,**kw:json.dumps(results).encode())
    if fault in ('none','drift'):
        report = readers.inspect(tmp_path,tmp_path,lambda: None)
        assert len(report['rows'])==24 and report['absent']==9 and not report['dispatch_authorized']
        if fault=='drift':
            report['rows'][0]['status']='absent'
            with pytest.raises(PermissionError):
                readers.assess(report['rows'])
    else:
        with pytest.raises(subprocess.CalledProcessError if fault=='missing' else PermissionError):
            readers.inspect(tmp_path,tmp_path,lambda: None)


@pytest.mark.parametrize('marker', ['STOP','PAUSE',None])
def test_missing_package_set(tmp_path, marker):
    if marker:
        (tmp_path/marker).touch()
    with pytest.raises(PermissionError):
        readers.stage(tmp_path)
