"""Independent observations from captured offline test reports."""
import json
import re

from ozagia.core.renewal_review import _unique


def expect_json(raw, expected):
    actual = json.loads(raw,object_pairs_hook=_unique)
    if json.dumps(actual,sort_keys=True,allow_nan=False)!=json.dumps(expected,sort_keys=True,allow_nan=False):
        raise ValueError('unexpected result document')


def pytest_count(raw, count, extra):
    text = raw.decode().strip()
    if not re.fullmatch(r'(?:\.+\s+\[ *\d+%\]\n)+'+re.escape(f'{count} passed, {extra}')+r' in [0-9.]+s',text):
        raise ValueError('unexpected pytest result')
    if sum(line.count('.') for line in text.splitlines()[:-1]) != count:
        raise ValueError('incomplete pytest progress')


def unittest_counts(raw, counts):
    text = raw.decode().strip()
    for count in counts:
        match = re.match(r'\.{'+str(count)+r'}\n-+\nRan '+str(count)+r' tests in [0-9.]+s\n\nOK(?:\n|$)',text)
        if not match:
            raise ValueError('unexpected unittest result')
        text = text[match.end():]
    if text:
        raise ValueError('extra unittest output')


def binding_counts(raw, rust, tap):
    text = raw.decode()
    summaries = re.findall(r'^test result: (.*)$', text, re.M)
    expected = f'ok. {rust} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in '
    if len(summaries)!=1 or not summaries[0].startswith(expected) or len(re.findall(r'^test .* \.\.\. ok$',text,re.M))!=rust:
        raise ValueError('unexpected Rust results')
    suites = text.split('TAP version 13\n')[1:]
    if len(suites)!=len(tap):
        raise ValueError('missing TAP suite')
    for suite, count in zip(suites,tap):
        expected = [('tests',str(count)),('suites','0'),('pass',str(count)),('fail','0'),
                    ('cancelled','0'),('skipped','0'),('todo','0')]
        if (re.findall(r'^# (tests|suites|pass|fail|cancelled|skipped|todo) (.*)$',suite,re.M)!=expected
                or re.search(r'^(not ok|Bail out!)',suite,re.M)
                or re.findall(r'^ok (\d+) ',suite,re.M)!=[str(i+1) for i in range(count)]):
            raise ValueError('unexpected TAP results')
