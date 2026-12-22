"""Read the model inventory from the same OpenCode executable used for turns."""

import json
import subprocess

from ozagia.core.inference_profiles import MODEL


def _get(executable, root, route):
    # OpenCode can return credentials in model settings and config documents.
    # Never log stdout or stderr, or return the original response.
    result = subprocess.run([executable, 'api', '--standalone', 'get', route], cwd=root,
                            capture_output=True, timeout=8, check=True)
    body = json.loads(result.stdout)
    return body.get('data') if isinstance(body, dict) else body


def _id(row, key='id'):
    if not isinstance(row, dict):
        return None
    provider, model = row.get('providerID'), row.get(key)
    if isinstance(provider, str) and isinstance(model, str):
        identifier = f'{provider}/{model}'
        if MODEL.fullmatch(identifier):
            return identifier
    return None


def default_model(executable, root):
    """Resolve only the configured default, without loading credentials or a catalog."""
    try:
        return _id(_get(executable, root, '/api/model/default'))
    except (OSError, ValueError, subprocess.SubprocessError):
        raise OSError('Could not resolve the OpenCode default model.') from None


def inventory(executable, root):
    try:
        default = _id(_get(executable, root, '/api/model/default'))
        models = _get(executable, root, '/api/model')
        documents = _get(executable, root, '/api/config')
        if not isinstance(models, list) or not isinstance(documents, list):
            raise ValueError('Unexpected OpenCode API response.')
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError('Could not read inference configuration from OpenCode.') from None
    choices = {}
    for row in models:
        identifier = _id(row)
        if identifier and row.get('enabled') is not False and row.get('type', 'chat') == 'chat':
            name = row.get('name')
            choices[identifier] = name[:120] if isinstance(name, str) else identifier
    compaction = None
    for document in documents:
        if not isinstance(document, dict) or document.get('type') != 'document':
            continue
        config = document.get('info')
        agents = config.get('agents') if isinstance(config, dict) else None
        agent = agents.get('compaction') if isinstance(agents, dict) else None
        if isinstance(agent, dict):
            compaction = _id(agent.get('model'), 'model') or compaction
    return {'default_model': default, 'configured_compaction_model': compaction,
            'models': [{'id': identifier, 'name': choices[identifier]} for identifier in sorted(choices)[:500]]}
