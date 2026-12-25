import json
from xml.etree import ElementTree as ET

import pytest
from ozagia.integrations.ozma import delivery_wire as wire


@pytest.mark.parametrize('fault',['none','fallback','skip','extra','wrong','duplicate','turns','bool','order','grant','sdk'])
def test_only_the_explicit_cross_language_run_is_evidence(fault):
    root = ET.Element('testsuites')
    suite = ET.SubElement(root,'testsuite',tests='1',errors='0',failures='0',skipped='0')
    case = ET.SubElement(suite,'testcase',name=wire.TEST,classname='tests.test_console_wire')
    if fault=='skip':
        suite.set('skipped','1')
    if fault=='extra':
        ET.SubElement(suite,'testcase')
    if fault=='wrong':
        case.set('name','test_unrelated')
    data = wire.expected()
    if fault=='turns':
        data['turns']=2
    if fault=='bool':
        data['turns']=True
    if fault=='order':
        data['calls'].reverse()
    if fault=='grant':
        data['approval']=True
    if fault=='sdk':
        data['sdk']='a'*40
    if fault!='fallback':
        props = ET.SubElement(case,'properties')
        for _ in range(2 if fault=='duplicate' else 1):
            ET.SubElement(props,'property',name='sdk_console',value=json.dumps(data))
    if fault=='none':
        assert wire.checked(ET.tostring(root))==dict(data,test=wire.TEST,tree=wire.JSON_TREE,status='passed')
    else:
        with pytest.raises(PermissionError):
            wire.checked(ET.tostring(root))
