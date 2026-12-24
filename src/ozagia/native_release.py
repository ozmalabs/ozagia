"""Reviewed release tags for a single published local fixture. No build or transport."""

import json
import re
from hashlib import sha256
from subprocess import CalledProcessError

from .native_forge_publication import _authorize, _publication
from .native_publication import MAIN


class Attestations:
    """Ephemeral publisher key for this disposable workspace only."""

    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self._key = Ed25519PrivateKey.generate()
        self.public = self._key.public_key()
        self.fingerprint = sha256(self.public.public_bytes_raw()).hexdigest()
        self.signatures = {}

    def verify(self, info, *, sign=False):
        from cryptography.exceptions import InvalidSignature
        if not info['released']:
            raise ValueError('unpublished release')
        message = b'ozagia.fixture.release/1\0' + json.dumps(info, sort_keys=True, separators=(',', ':')).encode()
        version = info['version']
        if sign and version not in self.signatures:
            self.signatures[version] = self._key.sign(message)
        if version not in self.signatures:
            return False
        try:
            self.public.verify(self.signatures[version], message)
        except InvalidSignature:
            raise ValueError('release attestation mismatch') from None
        return True


def _published(store, publication):
    repo, item, result, current = _publication(
        store, publication["integration"]["point"], publication["base"]
    )
    if result != publication or current != result["commit"]:
        raise ValueError("Publication changed")
    return repo, item, result, current


def _prepare(store, publication, version):
    if not isinstance(version, str) or not re.fullmatch(
        r"v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version
    ):
        raise ValueError("Use vMAJOR.MINOR.PATCH")
    repo, item, result, current = _published(store, publication)
    receipt = result["integration"]
    digest = sha256(store.source.read_bytes()).hexdigest()
    record = dict(
        schema="ozagia.local_release.v1",
        version=version,
        commit=current,
        package=result["package"],
        generation=receipt["generation"],
        integration=receipt["point"],
        check=receipt["check"],
        reviewers=result["reviewers"],
        publisher=store.client.actor,
        pack_sha256=digest,
    )
    message = json.dumps(record, sort_keys=True, separators=(",", ":"))
    body = (
        f"object {current}\ntype commit\ntag {version}\n"
        f"tagger Atlas <fixture@example.invalid> 1700000000 +0000\n\n{message}\n"
    ).encode()
    tag = repo.git("hash-object", "-t", "tag", "--stdin", data=body)
    return repo, item, record, body, tag


def _tags(repo):
    listing = repo.git('for-each-ref', '--count=33', '--format=%(refname) %(objectname) %(symref)', 'refs/tags/')
    tags = dict(line.split() for line in listing.splitlines())
    if len(tags) > 32:
        raise ValueError('Unexpected tag count')
    return tags


def release(client, publication, version, *, confirm=None):
    """Preview or commit an exact tag. Compare main and create the tag in one transaction."""
    with client._session("release") as store:
        repo, item, record, body, tag = _prepare(store, publication, version)
        ref = "refs/tags/" + version
        tags = _tags(repo)
        existing = tags.get(ref)
        if not existing and len(tags) >= 32:
            raise ValueError("Release limit reached")
        if existing and existing != tag:
            raise ValueError("Release version in use")
        if confirm is not None:
            if confirm != tag:
                raise ValueError("Release changed since preview")
            if not existing:
                if repo.git("mktag", data=body) != tag:
                    raise ValueError("Tag mismatch")
                _authorize(store, item, publication["integration"])
                client.require("release")
                commands = f"verify {MAIN} {record['commit']}\ncreate {ref} {tag}\n"
                try:
                    repo.git("update-ref", "--no-deref", "--stdin", data=commands.encode())
                except CalledProcessError:
                    if _tags(repo).get(ref) != tag:
                        raise ValueError("Release conflict") from None
                existing = _tags(repo).get(ref)
            if existing != tag:
                raise ValueError("Missing release")
        if existing and (
            repo.git("cat-file", "tag", tag) != body.decode().strip()
            or repo.head() != record["commit"]
        ):
            raise ValueError("Release verification failed")
        return dict(record, tag=tag, released=bool(existing))


class Releases:
    def __init__(self, client, publication, *, attestations=None):
        self.client, self.publication = client, publication
        self.attestations = attestations
        self.version = self.preview = None

    def view(self):
        self.client.require("read")
        self.client.require("release")
        if self.version:
            info = release(self.client, self.publication, self.version)
            self.preview = info["tag"]
            detail = (
                f"Local main: {info['commit']}\nPack generation: {info['generation']}\n"
                f"Pack SHA-256: {info['pack_sha256']}\nIntegration: {info['integration']}\n"
                f"Reviewers: {', '.join(info['reviewers'])}\nFixture check: {info['check']}\n"
                f"Tag: {info['tag']}\nNo build, upload or task completion."
            )
            if info["released"]:
                rows = [dict(id='return', label='Return to releases', detail=detail)]
                reviews = {}
                if self.attestations:
                    proof = f'Ed25519 · temporary key SHA-256: {self.attestations.fingerprint}\n{detail}'
                    if self.attestations.verify(info):
                        rows.append(dict(id='proof', label='Verified release attestation', detail=proof))
                    else:
                        rows.append(dict(id='sign', label='Sign release evidence', detail=proof))
                        reviews['sign'] = 'Sign the verified release record with this disposable key. No Git ref changes.'
                return dict(
                    title="Verified release · " + self.version,
                    show_details=True,
                    rows=rows, reviews=reviews,
                )
            return dict(
                title="Release preview",
                show_details=True,
                rows=[
                    dict(id="publish-tag", label="Create local tag " + self.version, detail=detail)
                ],
                reviews={"publish-tag": detail},
            )
        with self.client._session("release") as store:
            repo, _, _, _ = _published(store, self.publication)
            tags = _tags(repo)
        rows = [
            dict(
                id="return",
                label="Return to issue 42",
                detail="Enter a version above to preview a local tag.",
            )
        ]
        for ref, tag in sorted(tags.items()):
            version = ref.removeprefix("refs/tags/")
            rows.append(dict(id=ref, label=version, detail="Inspect and verify tag " + tag))
        return dict(
            title="Atlas · Local releases",
            input=dict(label="Version · e.g. v1.0.0", value=""),
            rows=rows,
            show_details=True,
        )

    def submit(self, value):
        if self.version:
            raise ValueError("Already reviewing")
        try:
            release(self.client, self.publication, value)
        except ValueError:
            return dict(
                self.view(),
                title="Cannot preview · use an available vMAJOR.MINOR.PATCH version (32 tags maximum)",
            )
        self.version = value
        return self.view()

    def open(self, key):
        if key in ('sign', 'proof') and self.version and self.preview and self.attestations:
            with self.client._session('release') as store:
                repo, item, record, body, tag = _prepare(store, self.publication, self.version)
                if (tag != self.preview or _tags(repo).get('refs/tags/' + self.version) != tag
                        or repo.git('cat-file', 'tag', tag) != body.decode().strip()):
                    raise ValueError('release changed')
                _authorize(store, item, self.publication['integration'])
                self.client.require('release')
                self.attestations.verify(dict(record, tag=tag, released=True), sign=key == 'sign')
        elif key == "publish-tag" and self.version and self.preview:
            release(self.client, self.publication, self.version, confirm=self.preview)
        elif key == "return":
            self.version = self.preview = None
        elif not self.version and key.startswith("refs/tags/"):
            self.version = key.removeprefix("refs/tags/")
        else:
            raise ValueError("Unknown release")
        return self.view()

    def back(self):
        if self.version:
            self.version = self.preview = None
            return self.view()
        return None
