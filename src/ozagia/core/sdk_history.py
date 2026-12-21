"""Keep reviewed service evidence addressable independently of tracking-ref movement."""
from ozagia.core import migration_delivery, sdk_context_bridge, sdk_optional, sdk_provider_matrix as matrix
from ozagia.core import sdk_range, sdk_tip


def service_view(source):
    return dict(source, sdk_tip=source['sdk_service'])


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_provider_matrix' not in stages:
        return
    prior = stages['sdk_range']['record']
    parent = stages['sdk_provider_matrix']['record']
    matrix.validate(work.results[parent])
    matrix.require(sdk_range.digest(work.results[prior]) == sdk_range.RESULT)

    # Reuse the original record and never substitute a newer tracking SHA.
    def run():
        from pathlib import Path
        queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                     sdk_provider_matrix=stages['sdk_provider_matrix'])
        return sdk_tip.compare(Path(member['root']), work.state, queue, work.results[prior]['selected'], packages)

    key = work.add('ozma-sdk', sdk_tip.KIND, sdk_tip.scope(sdk_tip.REV), run, parents=[prior, parent], heavy=True)
    if key not in work.results:
        return
    stages['sdk_service'] = sdk_tip.summary(key, sdk_tip.REV, work.results[key])
    view = service_view(stages)
    sdk_context_bridge.register(work, view, member, packages)
    sdk_optional.register(work, view, member)
    for name in ('sdk_context_bridge', 'sdk_optional'):
        if name in view:
            stages[name] = view[name]


def audit(graph, stages, queue, read, *, complete=False):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    names = {'sdk_service', 'sdk_context_bridge', 'sdk_optional'}
    if not complete and not names.intersection(stages) and not names.intersection(queue):
        return
    impl, published = service_view(stages), service_view(queue)
    matrix.require(published['sdk_tip']['tracking'] == sdk_tip.REV)
    sdk_tip.audit(graph, impl, published, read)
    for name, module in [('sdk_context_bridge', sdk_context_bridge), ('sdk_optional', sdk_optional)]:
        if complete or name in stages or name in queue:
            module.audit(graph, impl, published, read)
