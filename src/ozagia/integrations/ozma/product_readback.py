"""Read the three completed product checks without rerunning their workers."""
from hashlib import sha256
from pathlib import Path
import os
import re

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_products, sdk_media, sdk_os
from .catalog_follow import encode
from .local_authority import require


def completed(folder, name, binding, read):
    require(read(folder / (name + '.start')) == encode(binding))
    raw = read(folder / (name + '.json'))
    pin = sha256(raw).hexdigest()
    require(read(folder / (name + '.complete')) == digest([binding, pin]).encode())
    return parse(raw), pin


def transfer(prior, claim):
    require(type(prior['prior']) is int and prior['prior'] > 0 and type(claim['successor']) is int
            and claim['successor'] > 0 and claim['successor'] != prior['prior']
            and set(prior) == {'scope', 'prior'} and re.fullmatch('[a-f0-9]{64}', prior['scope']))
    require(encode(claim) == encode(dict(prior, successor=claim['successor'], overlap_denied=True,
            stale_denied=True, approval=None, dispatch_authorized=False, acceptance=None)))


def inspect(root, request, audit, private, comparison, pin, checkpoint):
    packet = Path(request['gateway_packet'])
    source = Path(request['source'])
    fixed = {}
    dirs = {d: d.lstat() for d in (packet, root, root.parent, root / 'maintenance/private')}

    def current():
        checkpoint()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(stamp(path) == before for path, before in fixed.items()))

    def read(path):
        current()
        fixed[path] = stamp(path)
        require(path.resolve(strict=True) == path and path.is_file())
        raw = load(path)
        current()
        return raw

    def profile(name):
        return digest(original(source, 'show', request['revision'] + ':src/ozagia/integrations/ozma/' + name).decode())

    current()
    claim = parse(read(root.parent / 'owner-transfer.json'))
    transfer(parse(read(root.parent / 'owner-start.json')), claim)
    intake = parse(read(root / 'intake.json'))
    sdk = comparison['merged']
    require(intake['revision'] == sdk == audit['revision'] and intake['comparison'] == digest(
            {k: v for k, v in comparison.items() if k not in ('history', 'predecessor')})
            and intake['history'] == comparison['history'] and intake['dispatch_authorized'] is False
            and intake['approval'] is intake['acceptance'] is None and intake['live_handover'] is False)
    require(sha256(read(packet / 'review.patch')).hexdigest() == sdk_media.GATEWAY_PATCH
            and sha256(read(packet / 'report.json')).hexdigest() == sdk_media.GATEWAY_REPORT)
    local = parse(read(root / 'maintenance/private/local.json'))
    require(local['revision'] == private['merge'] and local['report'] == private['after'])
    from ozagia.core.media_delivery import BASE
    binding = [digest(audit), digest(dict(local, reused=False)), sdk, BASE,
               sdk_media.GATEWAY_PATCH, sdk_media.GATEWAY_REPORT, profile('sdk_media.py')]
    media, first = completed(root, 'media', binding, read)
    gateway, second = completed(root, 'gateway', [binding, first], read)
    delivery_products.inspect(media, gateway, sdk, BASE)
    provider, third = completed(root, 'provider', [digest(audit), sdk, request['system'],
                                sdk_os.HANDOFF_REVISION, profile('sdk_os.py')], read)
    from . import span_revision
    archive = sdk_os.provider_archive(Path(request['sdk']),sdk) if sdk==span_revision.MERGED else sdk_os.CURSOR_ARCHIVE
    require(provider == dict(status='passed', tests=sdk_os.PROVIDER_TESTS, revision=sdk_os.HANDOFF_REVISION,
            sdk_revision=sdk, sdk_archive=archive, os_archive=sdk_os.ARCHIVES[sdk_os.HANDOFF_REVISION],
            host_lease=None, approval=None, acceptance=None, dispatch_authorized=False, live_handover=False))
    evidence = dict(claim=claim, intake=intake, media=first, gateway=second, provider=third,
                    private_merge=private['merge'], records=audit['records'], publication='awaiting_contributor')
    require(digest(evidence) == pin)
    current()
    return evidence
