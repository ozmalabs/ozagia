import pytest

from ozagia.integrations.ozma import sdk_storage_verifier as verifier, storage_isolation as iso


def test_denied_commit_does_not_consume_request():
    product,count,name=verifier.CASES[iso.CONFLICT_BLOB]
    assert product==iso.DENIED_BLOB and count==20 and iso.DENIED_TEST.endswith('.'+name)
    anchor=b"        self.check(caller, 'commit', item)\n"
    assert b'setdefault' in iso.denied_control(anchor)
    assert b"('quota', None)" in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.denied_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)
    with pytest.raises(PermissionError):
        verifier.control(anchor,count-1,name)


@pytest.mark.parametrize('status', ['quota','stale_revision'])
def test_conflicting_content_preserves_terminal_receipt(status):
    product,count,name=verifier.CASES[iso.REJECTED_BLOB]
    assert product==iso.CONFLICT_BLOB and count==19 and iso.CONFLICT_TEST.endswith('.'+name)
    anchor=b"                raise Refused('conflict')\n"
    mutated=iso.conflict_control(anchor,status)
    assert status.encode() in mutated and b'del self.receipts[key]' in mutated
    alternate=verifier.control(anchor,count,name)
    assert b'self.receipts[key] = content, outcome' in alternate and alternate!=mutated
    for value in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.conflict_control(value,status)
        with pytest.raises(PermissionError):
            verifier.control(value,count,name)
    with pytest.raises(PermissionError):
        iso.conflict_control(anchor,'committed')
    with pytest.raises(PermissionError):
        verifier.control(anchor,count-1,name)

@pytest.mark.parametrize('status', ['committed','quota','stale_revision'])
def test_rejected_receipt_controls(status):
    blob, count, name = verifier.CASES[iso.LOOKUP_BLOB]
    assert blob == iso.REJECTED_BLOB and count == 18 and iso.REJECTED_TEST.endswith('.'+name)
    source = b"        self.check(caller, 'lookup', content[0])\n"
    for mutate, denied in ((iso.rejected_control, status == 'committed'),
                           (lambda raw: verifier.control(raw,count,name), status != 'stale_revision')):
        for bad in (b'',source*2):
            with pytest.raises(PermissionError):
                mutate(bad)
        seen = []
        context = {'self':type('Observer',(),{'check':staticmethod(lambda *args: seen.append(args))}),
                   'outcome':(status,None),'caller':'a','content':('item',)}
        exec(b'def lookup():\n'+mutate(source)+b'        return outcome\n',context)
        assert context['lookup']() == (status,None)
        assert seen == ([('a','lookup','item')] if denied else [])
    with pytest.raises(PermissionError):
        verifier.control(source, count - 1, name)


def test_receipt_request_authority_controls():
    blob, count, name = verifier.CASES[iso.STALE_BLOB]
    assert blob == iso.LOOKUP_BLOB and count == 17 and iso.LOOKUP_TEST.endswith('.' + name)
    source = b"        self.check(caller, 'lookup', None)\n"
    assert iso.lookup_control(source) == b''
    assert verifier.control(source, count, name) == (
        b'        if (caller, request_id) in self.receipts:\n    ' + source
    )
    for bad in (b'', source * 2):
        with pytest.raises(PermissionError):
            iso.lookup_control(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad, count, name)
    with pytest.raises(PermissionError):
        verifier.control(source, count - 1, name)


def test_superseded_receipt_controls_are_distinct():
    blob, count, name = verifier.CASES[iso.REVOCATION_BLOB]
    assert blob == iso.HEAD_BLOB and count == 14 and iso.HEAD_TEST.endswith("." + name)
    source = b"            return outcome\n"
    assert b"self.heads[item] = outcome[1]" in iso.restore_old_head(source)
    fault = verifier.control(source, count, name)
    assert b"self.values[item, 'extra']" in fault and b"self.heads[item] =" not in fault
    for bad in (b"", source * 2):
        with pytest.raises(PermissionError):
            iso.restore_old_head(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad, count, name)


def test_quota_retry_checks_both_head_and_hidden_writes():
    blob, count, name = verifier.CASES[iso.HEAD_BLOB]
    assert blob == iso.QUOTA_BLOB and count == 15 and iso.QUOTA_TEST.endswith("." + name)
    source = b"            return outcome\n"
    assert b"self.heads[item]" in iso.quota_write(source)
    fault = verifier.control(source, count, name)
    assert b"self.values[item, 'orphan']" in fault and b"self.heads" not in fault
    for bad in (b"", source * 2):
        with pytest.raises(PermissionError):
            iso.quota_write(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad, count, name)
    with pytest.raises(PermissionError):
        verifier.control(source, 14, name)


@pytest.mark.parametrize(
    "covered,selected",
    [
        ([], "stale_revision"),
        (["quota"], "stale_revision"),
        (["stale_revision"], "quota"),
        (["quota", "stale_revision"], None),
    ],
)
def test_rejection_scan(covered, selected):
    statuses = ["stale_revision", "quota"]
    op = dict(
        guarantees=["persist stale_revision or quota as terminal rejection receipts"],
        repeatSafe=True,
        failures=dict.fromkeys(statuses),
    )

    def probe(status):
        return dict(
            tests=statuses,
            errors=[],
            excluded=[],
            failures=int(status in covered),
            failed_tests=[status] if status in covered else [],
        )

    assert iso.rejection_scan(op, statuses, probe)["selected"] == selected
    for key, value in [("guarantees", []), ("failures", {}), ("repeatSafe", False)]:
        with pytest.raises(PermissionError):
            iso.rejection_scan(dict(op, **{key: value}), statuses, probe)
    for key, value in [("tests", []), ("errors", ["x"]), ("excluded", ["x"]), ("failures", 2)]:
        with pytest.raises(PermissionError):
            iso.rejection_scan(op, statuses, lambda status: dict(probe(status), **{key: value}))


def test_stale_replay_hidden_write_after_precondition_changes():
    blob, count, name = verifier.CASES[iso.QUOTA_BLOB]
    assert blob == iso.STALE_BLOB and count == 16 and iso.STALE_TEST.endswith("." + name)
    source = b"            return outcome\n"
    assert b"self.heads[item]" in iso.rejection_write(source, "stale_revision")
    fault = verifier.control(source, count, name)
    assert b"self.values[item, 'orphan']" in fault and b"expected == self.heads.get(item)" in fault
    with pytest.raises(PermissionError):
        iso.rejection_write(source, "denied")


def test_denied_retry_checks_both_rejections_with_distinct_faults():
    product,count,name=verifier.CASES[iso.DENIED_BLOB]
    assert product==iso.RETRY_BLOB and count==21 and iso.RETRY_TEST.endswith('.'+name)
    anchor=b"        self.check(caller, 'commit', item)\n"
    assert b'del self.receipts[key]' in iso.denied_retry_control(anchor)
    assert b"'stale_revision'" in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.denied_retry_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)
    with pytest.raises(PermissionError):
        verifier.control(anchor,count-1,name)


def test_changed_rejection_retry_checks_authority_before_conflict():
    product,count,name=verifier.CASES[iso.RETRY_BLOB]
    assert product==iso.CHANGE_BLOB and count==22 and iso.CHANGE_TEST.endswith('.'+name)
    anchor=b"        self.check(caller, 'commit', item)\n"
    assert b"'quota'" in iso.denied_change_control(anchor)
    assert b"'stale_revision'" in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.denied_change_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)


def test_rejected_receipt_isolation_uses_distinct_terminal_outcomes():
    product,count,name=verifier.CASES[iso.CHANGE_BLOB]
    assert product==iso.SCOPE_BLOB and count==23 and iso.SCOPE_TEST.endswith('.'+name)
    anchor=b"        if (caller, request_id) not in self.receipts:\n            raise Refused('not_found')\n"
    assert b"'quota'" in iso.scope_control(anchor)
    assert b"'stale_revision'" in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.scope_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)


def test_rejected_request_reuse_by_a_second_caller():
    product,count,name=verifier.CASES[iso.SCOPE_BLOB]
    assert product==iso.REUSE_BLOB and count==24 and iso.REUSE_TEST.endswith('.'+name)
    anchor=b"        key = caller, request_id\n        if key in self.receipts:\n"
    assert b"'quota'" in iso.reuse_control(anchor)
    assert b"'stale_revision'" in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.reuse_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)


@pytest.mark.parametrize('hits',[[iso.TEST],[iso.REUSE_TEST],[iso.TEST,iso.REUSE_TEST],
                                  [iso.TEST,iso.TEST],[iso.TEST,iso.REUSE_TEST,iso.SCOPE_TEST]])
def test_caller_alias_detection_is_revision_specific(hits):
    for blob,expected in ((iso.SCOPE_BLOB,[iso.TEST]),(iso.REUSE_BLOB,[iso.TEST,iso.REUSE_TEST])):
        row=dict(failed_tests=hits,failures=len(hits))
        if hits==expected:
            assert iso.caller_hits(blob,row)==sorted(expected)
        else:
            with pytest.raises(PermissionError):
                iso.caller_hits(blob,row)


def test_collection_faults_share_only_with_a_common_authorizer():
    product,count,name=verifier.CASES[iso.REUSE_BLOB]
    assert product==iso.COLLECTION_BLOB and count==25 and iso.COLLECTION_TEST.endswith('.'+name)
    anchor=b"        self.receipts = {}\n        self.handles = {}\n"
    assert b'setdefault' in iso.collection_control(anchor)
    assert b'_peer' in verifier.control(anchor,count,name)
    for source in (b'',anchor*2):
        with pytest.raises(PermissionError):
            iso.collection_control(source)
        with pytest.raises(PermissionError):
            verifier.control(source,count,name)


def test_catalog_cursor_controls_have_distinct_failure_paths():
    product,count,name=verifier.CASES[iso.COLLECTION_BLOB]
    assert product==iso.CURSOR_BLOB and count==26 and iso.CURSOR_TEST.endswith('.'+name)
    source=(b"        self.cursors = {}\n"
            b"            previous, rows = self.cursors.get(cursor, (None, ()))\n"
            b"            self.cursors[next_cursor] = context, rows[1:]\n")
    assert b'setdefault' in iso.cursor_control(source)
    assert b'self.authorize._catalog.get' in verifier.control(source,count,name)
    for bad in (b'',source*2):
        with pytest.raises(PermissionError):
            iso.cursor_control(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad,count,name)
    with pytest.raises(PermissionError):
        verifier.control(source,25,name)


def test_cursor_candidate_matches_verifier_products(monkeypatch,tmp_path):
    import subprocess
    from ozagia.integrations.ozma import sdk_integration as integration
    def blob(data):
        return subprocess.check_output(['git','hash-object','--stdin'],input=data).decode().strip()
    previous=(integration.storage_product()+iso.ADDITION+iso.MEDIA_CASE+iso.REVISION_CASE+iso.ITEM_CASE+
              iso.EFFECT_CASE+iso.REVOCATION_CASE+iso.HEAD_CASE+iso.QUOTA_CASE+iso.STALE_CASE+
              iso.LOOKUP_CASE+iso.REJECTED_CASE+iso.CONFLICT_CASE+iso.DENIED_CASE+iso.RETRY_CASE+
              iso.CHANGE_CASE+iso.SCOPE_CASE+iso.REUSE_CASE+iso.COLLECTION_CASE).encode()
    assert blob(previous)==iso.COLLECTION_BLOB
    monkeypatch.setattr(integration,'git',lambda *_:previous)
    def tree(root,base,patch,data,*,path):
        assert blob(data)==verifier.CASES[blob(previous)][0] and path==iso.TARGET
        return 'checked'
    monkeypatch.setattr(integration.case,'candidate_tree',tree)
    assert integration.storage_candidate(tmp_path,'base')['candidate_tree']=='checked'
