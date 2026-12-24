"""C0: compare the four schema fixtures across six immutable SDK revisions."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core.consumer_intake import parse
from ozagia.core.migration_delivery import original
from ozagia.core.sdk_evidence import CURRENT
from ozagia.core.work_generation import digest
from .local_authority import require

TIP = '5460d16569d861253083282156a1dccc761a6e5c'
FIXTURE = '15b211ea55bb23d0d8680b6aa6c73d2bcaff5071'
INVENTORY = 'd5533e17a8df40e1022f1b6f154349ec4411cdb1e3276b6621ebdc8fb96724a5'
PACKAGES = '73da5cf787c56152d3062348470f19b41ce2708b024f146cd14aaea016c501dd'
NAMES = ('attr','attrs','jsonschema','jsonschema_specifications','referencing','rpds','typing_extensions.py')
DIRECTORY = 'b1e266bda794d6e484b022d0ecb2359833f55df7'
DOWNSTREAM = '6e524be1c827d17e9ce9bade11f6e0f5f514df99'
ZIGBEE = 'ac778d11f59e1386d474e82e08233975a3b1bd1c'
DETECTION = '00386c09f495bb5cc2525cd1a6fc5ba78afa9c98'
INTERACTION = '2e27392f34e6db57b15d2b159ede5a88e1b2b5c3'
READERS = ('directory-ir/1','zigbee-ir/1','detection-profile/1','interaction-draft/1')
MATRIX = (
    (DIRECTORY,None,None,None), (DIRECTORY,None,None,None),
    (DOWNSTREAM,ZIGBEE,DETECTION,None), (DIRECTORY,None,None,INTERACTION),
    (DIRECTORY,ZIGBEE,DETECTION,INTERACTION), (DIRECTORY,ZIGBEE,DETECTION,INTERACTION),
)

RUN = '''
import sys,json,copy
sys.path.insert(0,'/packages')
from jsonschema import Draft202012Validator
items=json.load(sys.stdin)
results=[]
for name, schema, value in items:
    Draft202012Validator.check_schema(schema)
    reader=Draft202012Validator(schema)
    reader.validate(value)
    invalid=copy.deepcopy(value)
    del invalid['schema']
    if not any(e.validator=='required' for e in reader.iter_errors(invalid)):
        raise ValueError('missing discriminator accepted')
    outcome='accepted'
    if name=='directory-ir/1':
        value['residuals'].append(dict(document='directory.graph',index=0,reason='uninterpreted-attribute-options'))
        errors=list(reader.iter_errors(value))
        if errors:
            if len(errors)!=1 or errors[0].validator!='enum' or list(errors[0].path)!=['residuals',0,'reason']:
                raise ValueError('unexpected boundary failure')
            outcome='residual rejected'
    results.append(outcome)
print(json.dumps(results))
'''


def stage(source, dest=None):
    require(source.resolve(strict=True) == source and source.is_dir())
    require(not any(os.path.lexists(source/n) for n in ('STOP','PAUSE')))
    files = sorted(f for n in NAMES for f in ([source/n] if (source/n).is_file() else (source/n).rglob('*'))
                   if f.is_file() and '__pycache__' not in f.parts)
    require(len(files) == 110)
    checksum = sha256()
    for path in files:
        require(path.resolve(strict=True) == path and path.stat().st_size <= 8388608)
        name = path.relative_to(source)
        raw = path.read_bytes()
        checksum.update(str(name).encode()+b'\0'+sha256(raw).digest())
        if dest is not None:
            (dest/name).parent.mkdir(parents=True, exist_ok=True)
            with (dest/name).open('xb') as stream:
                stream.write(raw)
    require(checksum.hexdigest() == PACKAGES)


def inspect(root, packages, checkpoint):
    root = Path(root).resolve(strict=True)
    packages = Path(packages).absolute()

    def guard():
        checkpoint()
        require(not any(os.path.lexists(d/n) for d in (root,root/'.ozagia',packages) for n in ('STOP','PAUSE')))

    guard()
    fixture = 'conformance/roundtrip/schema-migrations.json'
    for rev in (CURRENT,TIP):
        require(original(root,'rev-parse',rev+':'+fixture).decode().strip() == FIXTURE)
    data = parse(original(root,'cat-file','blob',FIXTURE))
    revisions = [*data['historical_revisions'],data['downstream_pin'],data['current_revision'],CURRENT,TIP]
    require(len(set(revisions)) == len(revisions) == len(MATRIX))
    rows, payload = [], []
    for revision, blobs in zip(revisions,MATRIX):
        guard()
        for name, blob in zip(READERS,blobs):
            item = data['schemas'][name]
            path = item['path']
            entry = original(root,'ls-tree','-z',revision,'--',path)
            require(entry == (f'100644 blob {blob}\t{path}\0'.encode() if blob else b''))
            rows.append(dict(revision=revision, reader=name, blob=blob, status='absent' if not blob else 'pending'))
            if blob:
                payload.append([name,parse(original(root,'cat-file','blob',blob)),item['fixture']])
    with tempfile.TemporaryDirectory() as tmp:
        stage(packages,Path(tmp))
        guard()
        raw = subprocess.check_output(['bwrap','--unshare-all','--die-with-parent','--ro-bind','/usr','/usr',
            '--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--proc','/proc','--dev','/dev',
            '--tmpfs','/tmp','--ro-bind',tmp,'/packages','--chdir','/tmp','--clearenv',
            '/usr/bin/python3','-IBS','-c',RUN],input=json.dumps(payload).encode(),timeout=30)
    guard()
    results = parse(raw)
    available = [r for r in rows if r['blob']]
    require(len(available) == len(results) == 15)
    for row, result in zip(available,results):
        require(result == ('residual rejected' if row['blob'] == DOWNSTREAM else 'accepted'))
        row.update(status='accepted', missing_schema='rejected')
        if row['reader'] == READERS[0]:
            row['boundary'] = result
    return assess(rows)


def assess(rows):
    require(digest(rows) == INVENTORY)
    return dict(task='ozma-sdk-coherence:sdk-coherence-01:C0',scope='offline schema readers only',
                fixture=FIXTURE,packages=PACKAGES,rows=rows,inventory=digest(rows),absent=9,
                review_required=True,approval=None,acceptance=None,dispatch_authorized=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sdk')
    parser.add_argument('packages')
    args = parser.parse_args()
    print(json.dumps(inspect(args.sdk,args.packages,lambda: None),sort_keys=True))
