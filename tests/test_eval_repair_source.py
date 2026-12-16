from ozagia.eval import repair_source


def test_declared_source_context_uses_only_matching_test_rules(tmp_path, monkeypatch):
    (tmp_path / 'handler.py').write_text('def handle():\n    return "record"\n')
    (tmp_path / 'other.py').write_text('def other():\n    return "other"\n')
    (tmp_path / 'alias.py').symlink_to('other.py')
    (tmp_path / 'test_lookup.py').write_text('def test_record():\n    assert True\n')
    monkeypatch.setattr(repair_source, 'workspace_pin', lambda _: 'current')
    monkeypatch.setattr(repair_source.testing, 'plan', lambda *args, **kwargs: {
        'changed_files': ['handler.py', 'other.py'],
        'test_coverage_declaration': {'status': 'valid', 'rules': [
            {'paths': ['handler.py', 'alias.py'], 'tests': ['test_lookup.py'], 'evidence': 'Returns a record.'},
            {'paths': ['other.py'], 'tests': ['test_other.py'], 'evidence': 'Other behavior.'},
        ]},
    })
    excerpts = repair_source.declared_source_context(tmp_path, ['test_lookup.py'])
    assert len(excerpts) == 1
    assert excerpts[0].startswith('[ozagia] Source evidence: handler.py, complete file')

    pins = iter(('current', 'changed'))
    monkeypatch.setattr(repair_source, 'workspace_pin', lambda _: next(pins))
    assert repair_source.declared_source_context(tmp_path, ['test_lookup.py']) == []


def test_direct_import_prefers_called_definition_in_declared_source(tmp_path, monkeypatch):
    (tmp_path / 'handler.py').write_text(
        'from .validation import check as validate\n'
        'from .unrelated import check_other\n'
        'def handle(record):\n'
        '    check_other(record)\n'
        '    return validate(record)\n'
    )
    (tmp_path / 'validation.py').write_text(
        'def check_catalog(record):\n    return record\n' + '\n' * 41
        + 'def check(value):\n    return value\n'
    )
    (tmp_path / 'unrelated.py').write_text('def check_other(value):\n    return value\n')
    monkeypatch.setattr(repair_source, 'workspace_pin', lambda _: 'current')
    monkeypatch.setattr(repair_source.testing, 'plan', lambda *args, **kwargs: {
        'changed_files': ['handler.py'],
        'test_coverage_declaration': {'status': 'valid', 'rules': [
            {'paths': ['handler.py', 'validation.py'], 'tests': ['test_lookup.py'], 'evidence': 'Returns a record.'},
        ]},
    })

    baseline = repair_source.declared_source_context(tmp_path, ['test_lookup.py'])
    linked = repair_source.declared_source_context(tmp_path, ['test_lookup.py'], follow_imports=True)

    assert len(baseline) == len(linked) == 2
    assert linked[0] == baseline[0]
    assert 'def check_catalog(record):' in baseline[1]
    assert 'def check(value):' in linked[1]
    assert 'def check_catalog(record):' not in linked[1]
