"""Independent observations from captured offline test reports."""
import json
import re

from ozagia.core.renewal_review import _unique

SECONDS = r'[0-9]+(?:\.[0-9]+)?s'


def expect_json(raw, expected):
    actual = json.loads(raw,object_pairs_hook=_unique)
    if json.dumps(actual,sort_keys=True,allow_nan=False)!=json.dumps(expected,sort_keys=True,allow_nan=False):
        raise ValueError('unexpected result document')


def pytest_count(raw, count, extra):
    text = raw.decode().strip()
    if not re.fullmatch(r'(?:\.+ +\[ *[0-9]{1,3}%\]\n)+'+re.escape(f'{count} passed, {extra}')+r' in '+SECONDS,text):
        raise ValueError('unexpected pytest result')
    completed = 0
    for line in text.splitlines()[:-1]:
        completed += line.count('.')
        if completed > count or int(line.split('[')[1][:-2]) != 100 * completed // count:
            raise ValueError('inconsistent pytest progress')
    if completed != count:
        raise ValueError('incomplete pytest progress')


def unittest_counts(raw, counts):
    text = raw.decode().strip()
    for count in counts:
        match = re.match(r'\.{'+str(count)+r'}\n-+\nRan '+str(count)+r' tests in '+SECONDS+r'\n\nOK(?:\n|$)',text)
        if not match:
            raise ValueError('unexpected unittest result')
        text = text[match.end():]
    if text:
        raise ValueError('extra unittest output')


def binding_counts(raw, rust, tap):
    text = raw.decode()
    rust_report, *suites = text.split('TAP version 13\n')
    lines = rust_report.strip().splitlines()
    if lines and lines[0] == f'running {rust} tests':
        lines = lines[1:]
    cases = [line for line in lines[:-1] if line]
    expected = f'ok. {rust} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in '
    if (not lines or not re.fullmatch(re.escape('test result: '+expected)+SECONDS, lines[-1])
            or len(set(cases)) != rust or len(cases) != rust
            or any(not re.fullmatch(r'test \S+ \.\.\. ok', line) for line in cases)):
        raise ValueError('unexpected Rust results')
    if len(suites)!=len(tap):
        raise ValueError('missing TAP suite')
    for suite, count in zip(suites,tap):
        expected = [('tests',str(count)),('suites','0'),('pass',str(count)),('fail','0'),
                    ('cancelled','0'),('skipped','0'),('todo','0')]
        if (re.findall(r'^# (tests|suites|pass|fail|cancelled|skipped|todo) (.*)$',suite,re.M)!=expected
                or re.search(r'^[ \t]*(not ok|Bail out!)|^ok .* # (?:SKIP|TODO)\b',suite,re.M|re.I)
                or re.findall(r'^1\.\.(.*)$',suite,re.M) != [str(count)]
                or re.findall(r'^ok (\d+) ',suite,re.M)!=[str(i+1) for i in range(count)]):
            raise ValueError('unexpected TAP results')
