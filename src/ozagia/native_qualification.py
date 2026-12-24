"""Read-only product qualification checklist for this build."""

GATES = {
    'F': ('Identity and fencing', (), 'Verify revocation and writer exclusion on independent hosts.'),
    'P': ('Platform installs', (), 'Verify protected signing and recovery on each supported platform.'),
    'S': ('Feed and scale', (), 'Measure live feed lag, input latency and memory on reference machines.'),
    'M': ('Remote review', ('F',), 'Verify remote publication and recovery across independent hosts.'),
    'L': ('Live inference', ('F',), 'Qualify provider budgets, loss recovery, drain and rollback.'),
    'W': ('General workers', ('L',), 'Resume a compatible worker across releases with fresh consent.'),
    'H': ('Human trials', ('M', 'W', 'P', 'S'), 'Run five paired product comparisons and accessibility trials.'),
    'U4': ('Release decision', ('H',), 'Require release owner approval and rollback evidence per workflow.'),
}


EVIDENCE = {
    'F': 'Six local processes · independent OIDC sessions · logout and role downgrade refused stale decisions',
    'P': 'Linux x86-64 · signed launcher recovered an interrupted install from verified staged files',
    'S': 'Local Unix worker feed · 100 fresh demo launches after seeding change · p95 458 ms',
    'M': 'Loopback HTTPS Git push · mutual TLS · verified readback after a lost reply',
    'L': 'Local Ollama · one reviewed Qt evaluation · 20 input and 3 output tokens · receipt reopened',
    'W': 'Two sandbox tasks · v1 to v2 checkpoint migration · fresh read consent',
    'H': 'Automated checks and trial scoring only · no participant results',
    'U4': 'Production controls remain gated. No release approval is available here.',
}


def gate_view(report, selected=None):
    if selected:
        label, parents, required = GATES[selected]
        rows = [dict(id='return', label='Return to previous view', detail='Build checklist'),
                dict(id='evidence', label='Recorded evidence', detail=EVIDENCE[selected]),
                dict(id='required', label='Still required', detail=required)]
        for key in parents:
            rows.append(dict(id=key, label='Inspect ' + GATES[key][0], detail='Open prerequisite · ' + key))
        return dict(title=f'{selected} · {label} · Open', rows=rows, show_details=True)
    version = report and report.get('version')
    status = f'Signed version {version}' if version else ('Digest checked' if report else 'Unchecked')
    rows = [dict(id='return', label='Return to settings', detail='Build checklist · no production authorization'),
            dict(id='runtime', label='Inspect startup evidence', detail=status + ' · this launch only')]
    for key, (label, parents, evidence) in GATES.items():
        dependency = 'Requires ' + ', '.join(parents) if parents else 'Local checks only'
        rows.append(dict(id=key, label=f'{key} · {label}', detail=f'{dependency} · {evidence}'))
    return dict(title='Release readiness · U4 blocked', rows=rows, show_details=True)
