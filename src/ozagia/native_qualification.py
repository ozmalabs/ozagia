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
    'F': 'Loopback OIDC · expired assurance, changed policy and revoked access blocked decisions',
    'P': 'Isolated Linux · signed runtime opened Qt under a separate UID · downgrade refused',
    'S': 'Local journal through Qt · 100 updates · p95 721 ms including write',
    'M': 'Seven loopback clients · competing revisions · one replacement and one integration',
    'L': 'Isolated Ollama · lost reply after generation · 2,176 units held · no replay',
    'W': 'Sandbox ledger · replacement application and worker resumed with fresh consent',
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
