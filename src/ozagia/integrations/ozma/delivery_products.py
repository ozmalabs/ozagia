"""Rebuild media and controller proposals after private integration; keep publication held."""
from hashlib import sha256
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse
from ozagia.core.work_generation import digest
from . import sdk_media
from .catalog_follow import once
from .local_authority import require
from .sdk_premerge import capacity_slot


def inspect(media, gateway, sdk, controller):
    check = media['check']
    require(media['sdk'] == sdk and media['status'] == 'verified' and media['published'] is False
            and media['handoff']['status'] == 'awaiting_contributor' and media['handoff']['base'] == controller
            and media['handoff']['publication_authorized'] is False and check['verified'] is True
            and check['baseline'] == 139 and check['passed'] == 148 and len(set(check['added'])) == 9
            and check['patch'] == media['patch'] and check['tree'] == media['handoff']['tree'])
    require(gateway['revision'] == controller and gateway['patch'] == sdk_media.GATEWAY_PATCH
            and gateway['tests'] == 20 and len(set(gateway['restored'])) == 5
            and gateway['callback']['pass'] is True and gateway['publication'] == 'awaiting_contributor')
    for result in (check, gateway):
        require(result['approval'] is result['acceptance'] is None and result['integrated'] is False
                and result['dispatch_authorized'] is result['live_handover'] is False)


def follow(args, audit, local, checkpoint):
    folder, packet, controller = args.folder, args.gateway_packet, args.controller
    dirs = {d: d.lstat() for d in (folder, packet, controller)}
    sdk = audit['revision']
    revision = sdk_media.head(controller)

    def guard():
        checkpoint()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(f / n) for f in (d, d / '.ozagia') for n in ('STOP', 'PAUSE')))
        require(sdk_media.head(controller) == revision)
        require(sha256(load(packet / 'review.patch')).hexdigest() == sdk_media.GATEWAY_PATCH
                and sha256(load(packet / 'report.json')).hexdigest() == sdk_media.GATEWAY_REPORT)

    with capacity_slot(args.lock, folder, args.controls, True):
        guard()
        binding = [digest(audit), digest(dict(local, reused=False)), sdk, revision,
                   sdk_media.GATEWAY_PATCH, sdk_media.GATEWAY_REPORT, digest(Path(sdk_media.__file__).read_text())]
        path, media_pin = once(folder, 'media', binding, lambda: sdk_media.media_packet(
            args.controls, controller, folder, dict(sdk=sdk), guard), guard)
        second, gateway_pin = once(folder, 'gateway', [binding, media_pin], lambda: sdk_media.gateway(
            controller, packet, folder, guard), guard)
        media, gateway = parse(load(path)), parse(load(second))
        inspect(media, gateway, sdk, revision)
        guard()
        return dict(media=media_pin, gateway=gateway_pin, sdk=sdk, controller=revision,
                    records=audit['records'], private_merge=local['revision'], publication='awaiting_contributor',
                    dispatch_authorized=False, approval=None, acceptance=None)
