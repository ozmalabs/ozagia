import pytest
from ozagia.integrations.ozma.delivery_eof import candidate


@pytest.mark.parametrize('fault',['none','crlf','multiple','line','wrong','extra','binary','outside','single','unterminated'])
def test_only_one_extra_final_lf(fault):
    name = 'src/ozagia/integrations/ozma/example.py'
    diagnostic = (name+':2: new blank line at EOF.\n').encode()
    raw = b'value = 3\n\n'
    if fault=='none':
        assert candidate(raw,diagnostic)==(name,'value = 3\n')
        return
    if fault=='crlf':
        raw = raw.replace(b'\n',b'\r\n')
    if fault=='multiple':
        raw+=b'\n'
    if fault=='line':
        diagnostic = diagnostic.replace(b':2:',b':3:')
    if fault=='wrong':
        diagnostic = diagnostic.replace(b'new blank line at EOF',b'trailing whitespace')
    if fault=='extra':
        diagnostic*=2
    if fault=='binary':
        raw=b'\0'+raw
    if fault=='outside':
        diagnostic = diagnostic.replace(b'example',b'../example')
    if fault=='single':
        raw=raw[:-1]
    if fault=='unterminated':
        raw=b'value="""\n\n'
    with pytest.raises((PermissionError,SyntaxError)):
        candidate(raw,diagnostic)


def test_private_repair_returns_roles_and_replays_without_another_edit(tmp_path,monkeypatch):
    import shutil
    from ozagia.integrations.ozma import delivery_eof as eof
    if not shutil.which('inotifywait'):
        capacity = eof.capacity_slot
        monkeypatch.setattr(eof,'capacity_slot',lambda lock,folder,controls,wait:capacity(lock,folder,controls,False))
    root,folder,controls,lock = (tmp_path/n for n in ('ozagia','repair','controls','capacity'))
    for d in (root,folder,controls):
        d.mkdir(mode=0o700)
    lock.touch()
    eof.git(root,'init','-q','--template=')

    def commit():
        eof.git(root,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--allow-empty','-qm','fixture')
        return eof.git(root,'rev-parse','HEAD').decode().strip()

    base = commit()
    path = 'src/ozagia/integrations/ozma/example.py'
    (root/path).parent.mkdir(parents=True)
    (root/path).write_bytes(b'value = 3\n\n')
    eof.git(root,'add','--',path)
    source = commit()
    args = root,base,source,path,folder,controls,lock
    (controls/'PAUSE').touch()
    with pytest.raises(PermissionError):
        eof.repair(*args)
    (controls/'PAUSE').unlink()
    assert not any(folder.iterdir())
    with eof.sdk_events.owner(folder),pytest.raises(eof.sdk_events.ScopeBusy):
        eof.repair(*args)
    result = eof.repair(*args)
    assert result['vacant'] and result['rollback']=='restored'
    from ozagia.integrations.ozma.delivery_pipeline import checked_source
    replay = checked_source(base,source,controls,lock,folder,lambda:None,source=root)
    assert replay['status']=='repair_review_required' and replay['receipt']==result['receipt']
    assert replay['path']==path and replay['source']==source and not replay['publication_authorized']
    assert (folder/'checkout'/path).read_bytes()==b'value = 3\n' and (root/path).read_bytes()==b'value = 3\n\n'
    before = {p:p.lstat().st_ctime_ns for p in folder.rglob('*')}
    assert eof.repair(*args)==result and before=={p:p.lstat().st_ctime_ns for p in folder.rglob('*')}
    (folder/'repair.complete').unlink()
    with pytest.raises(PermissionError):
        eof.repair(*args)
