import json
import pytest
from ozagia.integrations.ozma import span_intake as span, span_revision


@pytest.mark.parametrize('fault',['none','missing','other','extra','repeated','bool','dispatch','zero'])
def test_span_only_from_one_recorded_watcher_selection(fault):
    pin = 'a'*64
    row = dict(snapshot='snapshot',selected=[pin],now_ms=123,dispatch_authorized=False)
    if fault=='missing':
        row['selected']=[]
    if fault=='other':
        row['snapshot']='other'
    if fault=='extra':
        row['selected']*=2
    if fault=='bool':
        row['now_ms']=True
    if fault=='zero':
        row['now_ms']=0
    if fault=='dispatch':
        row['dispatch_authorized']=True
    lines = [json.dumps(row).encode()]*(2 if fault=='repeated' else 1)
    if fault=='none':
        event = span.selection(lines,'snapshot',pin,456000000)
        assert event['time_ns']=='123000000' and event['observed_ns']=='456000000'
        assert event['coverage']=='partial' and event['purpose']=='selection' and event['id']==pin
        return
    with pytest.raises(PermissionError):
        span.selection(lines,'snapshot',pin,456000000)


@pytest.mark.parametrize('fault',['head','base','tree','paths'])
def test_span_squash_has_a_distinct_provider_archive(fault):
    row = [span.MERGED,span.JSON_MERGED,span.TREE]
    if fault!='paths':
        row[['head','base','tree'].index(fault)]='0'*40
    with pytest.raises(PermissionError):
        span_revision.verify(lambda *args:b'wrong',None,row)
