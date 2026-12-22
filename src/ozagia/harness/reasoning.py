"""Choose effort at turn boundaries, before OpenCode starts its tool loop."""
import os
import re


GLIMMER = 'muse-glimmer/glimmer'
ASTRA = '9router/gpt-6.3-astra'


def astra_route(request):
    """Classify the current user request only, before composing worker context."""
    from ozagia.integrations.ozma._delta.inference_mesh import classify
    return {'design': 'complex design', 'escalation': 'explicit escalation'}.get(classify(request)['task'])


LEVELS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max')
_RISK = re.compile(r'\b(?:deadlocks?|race conditions?|concurren(?:cy|t)|data loss|'
                   r'crash recovery|authorization|authentication|threat model|'
                   r'(?:data|database|schema) migrations?)\b', re.I)


def select(model, kind, *, task='', dependencies=(), retry=False, handovers=0):
    if model != GLIMMER:
        return None
    setting = os.environ.get('OZAGIA_REASONING_EFFORT', 'auto').strip().lower()
    if setting == 'default':
        return None
    if setting != 'auto':
        if setting not in LEVELS:
            raise ValueError('OZAGIA_REASONING_EFFORT must be auto, default or ' + ', '.join(LEVELS))
        return setting, 'explicit'
    if handovers >= 2 or (retry and handovers):
        return 'high', 'repeated recovery'
    if _RISK.search(task):
        return 'high', 'high-risk assignment'
    if retry or handovers:
        return 'medium', 'retry' if retry else 'context handover'
    if len(dependencies) > 1:
        return 'medium', 'multiple prerequisites'
    if kind in {'plan', 'project-plan', 'roadmap-review', 'review'}:
        return 'medium', 'planning or review'
    return 'low', 'routine assignment'


def configure(config, model, kind, **signals):
    decision = select(model, kind, **signals)
    if decision is None:
        return None
    effort, reason = decision
    provider, name = model.split('/', 1)
    models = config.setdefault('providers', {}).setdefault(provider, {}).setdefault('models', {})
    models.setdefault(name, {}).setdefault('body', {})['reasoning_effort'] = effort
    return {'effort': effort, 'reason': reason}
