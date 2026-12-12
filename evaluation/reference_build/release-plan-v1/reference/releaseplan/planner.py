"""Validate the full task graph and compute dependency-ordered batches."""


def load_tasks(manifest):
    if not isinstance(manifest, dict) or not isinstance(manifest.get('tasks'), list):
        raise ValueError('expected a tasks array')
    tasks = {}
    for row in manifest['tasks']:
        if not isinstance(row, dict):
            raise ValueError('expected a task object')
        task = row.get('id')
        if not isinstance(task, str) or not task or task in tasks:
            raise ValueError('invalid or duplicate task ID')
        requires = row.get('requires')
        if (not isinstance(requires, list) or any(not isinstance(key, str) for key in requires)
                or len(requires) != len(set(requires))):
            raise ValueError(f'invalid dependencies for {task}')
        priority, done = row.get('priority', 0), row.get('done', False)
        if type(priority) is not int or type(done) is not bool:
            raise ValueError(f'invalid priority or done flag for {task}')
        tasks[task] = (requires, priority, done)
    return tasks


def dependency_order(tasks):
    """Validate and topologically order the whole graph without recursion."""
    counts = {}
    dependents = {task: [] for task in tasks}
    for task, (requires, _, _) in tasks.items():
        counts[task] = len(requires)
        for key in requires:
            if key not in tasks:
                raise ValueError(f'unknown dependency: {key}')
            dependents[key].append(task)
    order = [task for task, count in counts.items() if count == 0]
    for task in order:
        for child in dependents[task]:
            counts[child] -= 1
            if counts[child] == 0:
                order.append(child)
    if len(order) != len(tasks):
        raise ValueError('dependency cycle')
    return order


def make_plan(manifest, targets, jobs):
    if jobs < 1:
        raise ValueError('jobs must be positive')
    tasks = load_tasks(manifest)
    ordered = dependency_order(tasks)
    if set(targets) - tasks.keys():
        raise ValueError('unknown target')
    selected = set(targets or tasks)
    for task in reversed(ordered):
        if task in selected:
            selected.update(tasks[task][0])

    done = {task for task, (_, _, completed) in tasks.items() if completed}
    pending = selected - done
    batches = []
    while pending:
        ready = [task for task in pending if all(key in done for key in tasks[task][0])]
        if not ready:
            raise ValueError('unresolved prerequisites')
        batch = sorted(ready, key=lambda task: (tasks[task][1], task))[:jobs]
        batches.append(batch)
        done.update(batch)
        pending.difference_update(batch)
    return batches
