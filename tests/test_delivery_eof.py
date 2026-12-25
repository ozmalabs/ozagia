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
