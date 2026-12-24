import json
import pytest
from ozagia.integrations.ozma import sdk_history_check as history


@pytest.mark.parametrize(
    "fault", ["ok", "tree", "extra", "pin", "branch", "gap", "repeat", "drift", "pause", "partial",
              "paired", "paired_tree", "paired_pin", "paired_repeat"]
)
def test_history(tmp_path, monkeypatch, fault):
    rows = []
    manifest = tmp_path / "history.json"
    for n in (1, 2):
        rev = str(n) * 40
        plan = dict(runs=dict(history.ci.ROLE_RUNS))
        if fault == "partial":
            plan["runs"].pop("Controller HTTP snapshot")
        (tmp_path / f"sdk-{rev[:8]}-review.json").write_text(json.dumps(plan))
        (tmp_path / f"sdk-{rev[:8]}-ci.json").write_text(json.dumps([n]))
        rows.append(
            dict(
                number=n,
                mergeCommit=dict(oid=rev),
                baseRefOid=str(n - 1) * 40,
                headRefOid="e" * 40,
                headTree="d" * 40,
                state="MERGED",
                baseRefName="main",
                review_pin=history.digest(plan),
            )
        )
    if fault == "branch":
        rows[0]["baseRefName"] = "other"
    if fault == "gap":
        rows[1]["baseRefOid"] = "3" * 40
    if fault == "pause":
        (tmp_path / "STOP").touch()
    data = dict(schema="org.ozagia.sdk-storage-history/1", rows=rows)
    if fault.startswith('paired'):
        from ozagia.integrations.ozma import sdk_branch_inventory as branch
        data['schema'] = 'org.ozagia.sdk-storage-history/2'
        for row in rows:
            n = row['number']
            row.update(headRefName='dev/example',headRefOid=str(n+3)*40,
                       branch_pin='wrong' if fault=='paired_pin' else history.digest([n]))
            (tmp_path/f'sdk{n}-premerge.json').write_text(json.dumps([n]))
        monkeypatch.setattr(branch, 'inventory', lambda capture, *args: dict(
            runs=[1 if fault=='paired_repeat' else 100+capture[0]], jobs=12, steps=122))
    manifest.write_text(json.dumps(data))

    def git(root, command, *args):
        if command == "show":
            if args[-2] == '--format=%H %P %T':
                item = rows[int(args[-1][0])-4]
                return ' '.join([args[-1], item['baseRefOid'], 'bad' if fault=='paired_tree' else item['headTree']]).encode()
            return (
                rows[int(args[-1][0]) - 1]["baseRefOid"]
                + " "
                + ("c" if fault == "tree" else "d") * 40
            ).encode()
        if command == "diff":
            return history.TARGET.encode() + b"\0" + (b"other\0" if fault == "extra" else b"")
        assert command == "ls-tree"
        return b"100644 blob abc"

    def inspect(capture, **kwargs):
        if fault == "drift":
            manifest.write_text("{}")
        return dict(verified=True, runs=[1] if fault == "repeat" else capture, jobs=7, steps=69)

    monkeypatch.setattr(history, "git", git)
    monkeypatch.setattr(history.ci, "inspect", inspect)

    def compare():
        return history.compare(
            tmp_path, manifest, "wrong" if fault == "pin" else history.digest(data)
        )

    if fault == 'paired':
        result = compare()
        assert result['steps']==382 and result['jobs']==38 and not result['live_handover']
    elif fault == "ok":
        result = compare()
        assert result["steps"] == 138 and result["approval"] is None and not result["live_handover"]
    else:
        with pytest.raises(PermissionError):
            compare()


@pytest.mark.parametrize('fault',['ok','pause','occupied','pin','drift','cross','gap','overwrite','invalid','prior'])
def test_create_only_paired_extension(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_branch_inventory as branch
    source=tmp_path/'source'
    source.mkdir()
    dest=tmp_path/'result'
    tmp_path.chmod(0o700)
    def save(name,data):
        path=source/name
        path.write_text(json.dumps(data))
        return path
    first='a'*40
    rev='b'*40
    prior=dict(number=1,ci=dict(revision=first))
    data=dict(schema='org.ozagia.sdk-storage-history/2',rows=[prior])
    manifest=save('history.json',data)
    for name in ('sdk1-premerge.json','sdk-aaaaaaaa-ci.json','sdk-aaaaaaaa-review.json'):
        save(name,[])
    plan=dict(schema='org.ozagia.sdk-ci-review/1',revision=rev,capture='c'*64,
              runs={name:i for i,name in enumerate(history.ci.ROLE_RUNS,1)})
    pr=dict(number=2,headRefOid='d'*40,headRefName='dev/work',baseRefName='main',
            baseRefOid='other' if fault=='gap' else first,state='MERGED',mergeCommit=dict(oid=rev),
            isCrossRepository=fault=='cross')
    capture=dict(plan=plan,status='review_required',approval=None,acceptance=None,dispatch_authorized=False,
                 proposed_pin=history.digest(plan),verified=False,pr=pr,branch_checks={},
                 capture=plan['capture'],run_file=plan['capture']+'-runs.json')
    proposed=save('proposed.json',capture)
    rows=save(capture['run_file'],[])
    before=save('before.json',[])
    if fault=='occupied':
        dest.mkdir()
    if fault=='pause':
        save('PAUSE',{})
    def compare(root,path,pin):
        if path==manifest:
            return dict(deliveries=[prior])
        if fault=='drift':
            rows.write_text('[1]')
        if fault=='overwrite':
            dest.mkdir(exist_ok=True)
            (dest/'saved').write_text('keep')
        return dict(deliveries=[{} if fault=='prior' else prior,pr],manifest=pin)
    monkeypatch.setattr(history,'compare',compare)
    monkeypatch.setattr(history,'git',lambda *args:b'tree')
    monkeypatch.setattr(history.ci,'inspect',lambda *args,**kw:dict(verified=fault!='invalid'))
    monkeypatch.setattr(branch,'inventory',lambda *args:{})
    def run():
        return history.extend(tmp_path,manifest,history.digest(data),proposed,
                              'bad' if fault=='pin' else history.digest(plan),before,dest,lambda:None)
    if fault=='ok':
        assert run()['manifest']==history.digest(json.loads((dest/'history.json').read_bytes()))
        assert json.loads(manifest.read_bytes())==data
    elif fault=='overwrite':
        from ozagia.core.project_backup import ProjectBackupError
        with pytest.raises(ProjectBackupError):
            run()
        assert (dest/'saved').read_text()=='keep'
    else:
        with pytest.raises((ValueError,PermissionError)):
            run()
        assert not (dest/'history.json').exists()
