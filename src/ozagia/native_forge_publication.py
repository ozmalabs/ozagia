"""Single-round publication rehearsal. No destination, checkout or transport API."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .integrations.ozma.pack import Package
from .native_forge import Client, initialize
from .native_publication import MAIN, StalePublication, _Bare


def _seed(repo, source, generation, package):
    with Package.open(source) as pack:
        pack.verify(expected=generation)
        if pack.id != package:
            raise ValueError("wrong base package")
        return repo.commit(repo.tree(pack), dict(package=package, generation=generation))


def provision(client):
    """Once, before any proposal, in a disposable native_forge store."""
    with client._session("publish") as store:
        if store.items:
            raise ValueError("provision before review")
        repo = _Bare(store.root, create=True)
        base = _seed(repo, store.source, store.base, store.package)
        repo.advance("0" * len(base), base)
        return base


def _authorize(store, item, receipt):
    client = store.client
    if store.assurance(item) != receipt["check"]:
        raise ValueError("wrong check")
    for actor, action in [
        (receipt["actor"], "integrate"),
        (store.checks[item["id"]]["actor"], "check"),
    ]:
        if any(client._authorize(actor, grant) is not True for grant in ("read", action)):
            raise PermissionError("revoked evidence actor")
    client.require("read")
    client.require("publish")


def _publication(store, integration, expected):
    client = store.client
    if len(store.receipts) != 1:
        raise ValueError("one integrated round required")
    receipt = next(iter(store.receipts.values()))
    item = store.current(receipt["decision"], "accepted")
    if (
        integration != receipt["point"]
        or store.target["point"] != receipt["target"]
        or store.base != receipt["generation"]
    ):
        raise ValueError("stale integration receipt")
    _authorize(store, item, receipt)
    repo = _Bare(store.root)
    base = _seed(repo, store.root / "source.ozma", receipt["base"], store.package)
    if type(expected) is not str or expected != base:
        raise ValueError("wrong pre-review Git base")
    with Package.open(store.source) as pack:
        store.verify_source(pack, receipt["base"])
        tree = repo.tree(pack)
    if tree == repo.git("rev-parse", base + "^{tree}"):
        raise ValueError("empty publication")
    record = dict(
        kind="orchard-publication-v1",
        publisher=client.actor,
        integration=receipt,
        package=store.package,
        ref=MAIN,
        base=base,
        tree=tree,
        reviewers=sorted(item["votes"]),
    )
    commit = repo.commit(tree, record, base)
    current = repo.head()
    repo.git("fsck", "--strict", "--no-dangling", commit)
    _authorize(store, item, receipt)
    return repo, item, dict(record, commit=commit), current


def publish(client, *, integration, expected):
    """Publish or reconcile the exact integration point against the pre-review Git OID."""
    with client._session("publish") as store:
        repo, _, result, current = _publication(store, integration, expected)
        base, commit = result["base"], result["commit"]
        if current == base:
            repo.advance(base, commit)
        elif current != commit:
            raise StalePublication(base, current, commit)
        current = repo.head()
        if current != commit:
            raise StalePublication(base, current, commit)
        return result


def _grants(actor, action):
    return action in {
        "ada": {"read", "propose"},
        "bea": {"read", "review"},
        "cy": {"read", "review"},
        "ci": {"read", "check"},
        "host": {"read", "integrate", "publish"},
    }.get(actor, set())


def rehearsal(stack):
    """Create an integrated fixture; publication still requires a separate action."""
    tmp = Path(stack.enter_context(TemporaryDirectory()))
    source, root = tmp / "orchard.ozma", tmp / "forge"
    with Package.create(source) as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put(
                "file:README.md", b"Orchard\n", metadata=dict(path="README.md", git_mode="100644")
            )
        base = pack.head
    initialize(root, source, expected=base, reviewers=["bea", "cy"])

    def connect(actor):
        return Client(root, actor, authorize=_grants)

    host = connect("host")
    expected = provision(host)
    proposal = connect("ada").propose(
        {"file:README.md": b"Apple orchard\n"},
        base=base,
        title="Name the fruit",
        issue="task:7",
        session="session:3",
    )
    check = connect("ci").check(proposal, passed=True, evidence="synthetic:orchard")["point"]
    vote = connect("bea").review(proposal, approve=True, check=check)
    decision = connect("cy").review(vote, approve=True, check=check)
    return Publication(host, expected, host.integrate(decision))


class Publication:
    at_root = True

    def __init__(
        self,
        client,
        expected,
        receipt,
        *,
        summary="README.md: Orchard → Apple orchard",
        project="Orchard",
    ):
        self.summary, self.project = summary, project
        self.client, self.expected, self.receipt = client, expected, receipt
        self.result = None

    def view(self):
        self.client.require("read")
        self.client.require("publish")
        detail = (
            f"{self.summary}\nReviewers: bea, cy\n"
            f"Synthetic check: {self.receipt['check']}\nIntegration: {self.receipt['point']}\n"
            f"Pack: {self.receipt['generation']}\nExpected main: {self.expected}"
        )
        if self.result:
            detail += f"\nPublished commit: {self.result['commit']}"
        action = "reconcile" if self.result else "publish"
        label = "Verify publication again" if self.result else "Publish to disposable main"
        return dict(
            title=f"{self.project} · Local Git rehearsal",
            show_details=True,
            rows=[dict(id=action, label=label, detail=detail)],
            reviews={action: detail},
        )

    def open(self, row_id):
        if row_id == self.view()["rows"][0]["id"]:
            self.result = publish(
                self.client, integration=self.receipt["point"], expected=self.expected
            )
        return self.view()

    def back(self):
        return None
