"""Run the installed SDK host against disposable workflows and validate actual frames offline."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
from math import ceil
from pathlib import Path
import platform
import subprocess
from time import perf_counter_ns
from unittest.mock import patch

from jsonschema import Draft202012Validator

from ozagia import native_host
from ozagia.native_workspace import demo_workspace, run_native
from ozagia.native_intent import Frame


def validators(sdk):
    result = {}
    for name in ('application', 'interface-intent', 'interaction'):
        spec = subprocess.check_output([
            'git', '-C', sdk, 'show', f'{native_host.SDK}:spec/schemas/display/{name}-draft-1.schema.json',
        ])
        schema = json.loads(spec)
        Draft202012Validator.check_schema(schema)
        result[name] = Draft202012Validator(schema)
    return result


def trace(schemas):
    """Validate compiler output and correlate activations to that exact frame before callbacks."""
    frames = []
    activations = []
    original = native_host._Host.sdk
    original_admit = Frame.admit
    authored = []

    def admit(frame, directory, view):
        schemas['application'].validate(frame.application)
        schemas['interface-intent'].validate(frame.intent)
        schemas['interaction'].validate(frame.interaction('selection', frame.handles[0]))
        authored.append(frame.revision)
        return original_admit(frame, directory, view)

    def checked(host, operation, source, arg):
        result = original(host, operation, source, arg)
        if operation == 'bind':
            records = json.loads(result)
            app, intent = records['application'], records['intent']
            schemas['application'].validate(app)
            schemas['interface-intent'].validate(intent)
            if not all(task['application_task'] in app['tasks'] for task in intent['tasks']):
                raise ValueError('dangling task')
            frames.append(app['revision'])
        if operation == 'propose':
            proposal = json.loads(result)
            application = json.loads(source)['application']
            task = proposal['target']
            if (proposal['revision'] != frames[-1] or proposal['app'] != application['app_id'] or
                    application['tasks'][task] != proposal['task']):
                raise ValueError('unbound event')
            record = dict(schema='org.ozma.interaction/1', app_id=proposal['app'], revision=frames[-1],
                          kind='invoke', task=task, request_id=f'activation-{len(activations)}',
                          arguments={} if proposal['value'] is None else {'value': proposal['value']})
            schemas['interaction'].validate(record)
            activations.append(proposal['task']['operation'])
        return result

    with ExitStack() as stack, patch.object(native_host._Host, 'sdk', checked):
        stack.enter_context(patch.object(Frame, 'admit', admit))
        shell = demo_workspace(stack)
        sections = {}
        for section in shell.sources:
            view = shell.browse(section)
            if not view['rows'] or 'Snapshot unavailable' in view['title']:
                raise RuntimeError(f'{section} unavailable')
            evidence = run_native(shell, keys=iter(['render']))
            sections[section] = evidence['surface']
        diff = shell.open(next(k for k, v in shell.actions.items() if v[1] == 'diff'))
        shell.open(next(k for k, v in shell.actions.items() if v[1] == 'impact'))
        result = run_native(shell, keys=iter(['graph-click', 'escape', 'escape', 'render']))
        if (shell.current['rows'][0]['detail'] != diff['rows'][0]['detail'] or
                shell.actions[result['focus']][1] != 'impact'):
            raise RuntimeError('graph return lost the original comparison')
        shell = demo_workspace(stack)
        run_native(shell, keys=iter(['space', 'tab-space', 'tab-space', 'tab-space', 'space', 'render']))
        controller = shell.controllers['decisions']
        state = controller.store.materialize()
        if (len(state.decisions) != 1 or state.attempts or
                [row['id'] for row in controller.queue()['rows']] != ['review-source']):
            raise RuntimeError('decision readback mismatch')
    return dict(sections=sections, validated_frames=len(frames), authored_frames=len(authored),
                events=activations, decisions=1, attempts=0)


def timing(count):
    """One QApplication per sample; includes resolver, Qt layout and window grab, excludes setup."""
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('decisions')
        samples = []
        for _ in range(count):
            start = perf_counter_ns()
            run_native(shell, keys=iter(['render']))
            samples.append((perf_counter_ns() - start) / 1e6)
        return dict(runs=count, p95_ms=round(sorted(samples)[ceil(count * .95) - 1], 3),
                    samples_ms=[round(v, 3) for v in samples])


def interaction_timing(count):
    """Time current frame draw, key delivery and next frame resolution before its paint."""
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('decisions')
        samples = []

        def keys():
            # The next key is requested only after authoring and resolving the fresh frame.
            for n in range(count):
                start = perf_counter_ns()
                yield 'space'
                samples.append((perf_counter_ns() - start) / 1e6)
                if ('Inspect decision' in shell.current['title']) != (n % 2 == 0):
                    raise RuntimeError('wrong transition')
            yield 'render'

        run_native(shell, keys=keys())
        return dict(runs=count, p95_ms=round(sorted(samples)[ceil(count * .95) - 1], 3),
                    samples_ms=[round(v, 3) for v in samples])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=100)
    args = parser.parse_args()
    if args.runs <= 0:
        parser.error('positive runs required')
    print(json.dumps(dict(sdk=native_host.SDK, python=platform.python_version(), machine=platform.machine(),
                          trace=trace(validators(args.sdk)), paint=timing(args.runs),
                          transitions=interaction_timing(args.runs)), indent=2))
