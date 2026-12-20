"""Deterministic, bounded planning over consumer-to-supplier dependencies."""

from collections import deque


def _reverse(dependencies: dict[str, list[str]]) -> dict[str, set[str]]:
    reverse: dict[str, set[str]] = {}
    for consumer, suppliers in dependencies.items():
        reverse.setdefault(consumer, set())
        for supplier in suppliers:
            reverse.setdefault(supplier, set()).add(consumer)
    return reverse


def _components(nodes: set[str], dependencies: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Kosaraju; edge direction here is consumer -> supplier."""
    graph = {n: sorted({s for s in dependencies.get(n, []) if s in nodes}) for n in nodes}
    reverse: dict[str, list[str]] = {n: [] for n in nodes}
    for n, adjacent in graph.items():
        for other in adjacent:
            reverse[other].append(n)
    for adjacent in reverse.values():
        adjacent.sort()

    seen: set[str] = set()
    finish: list[str] = []
    for start in sorted(nodes):
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(graph[start]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                finish.append(node)
                stack.pop()
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(graph[child])))

    seen.clear()
    result: list[list[str]] = []
    for start in reversed(finish):
        if start in seen:
            continue
        component: list[str] = []
        stack = [start]
        seen.add(start)
        while stack:
            node = stack.pop()
            component.append(node)
            for child in reverse[node]:
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        result.append(sorted(component))
    return result


def plan(dependencies: dict[str, list[str]], changed: list[str]) -> dict:
    """Plan changed nodes and their transitive consumers, suppliers first."""
    reverse = _reverse(dependencies)
    affected = set(changed)
    queue = deque(sorted(affected))
    while queue:
        for consumer in sorted(reverse.get(queue.popleft(), ())):
            if consumer not in affected:
                affected.add(consumer)
                queue.append(consumer)
    components = _components(affected, dependencies)
    owner = {node: i for i, component in enumerate(components) for node in component}
    # Condensation edges are supplier component -> consumer component.
    outgoing: list[set[int]] = [set() for _ in components]
    indegree = [0] * len(components)
    for consumer in affected:
        ci = owner[consumer]
        for supplier in dependencies.get(consumer, []):
            si = owner.get(supplier)
            if si is not None and si != ci and ci not in outgoing[si]:
                outgoing[si].add(ci)
                indegree[ci] += 1
    ready = [i for i, count in enumerate(indegree) if not count]
    waves: list[list[list[str]]] = []
    while ready:
        ready.sort(key=lambda i: components[i])
        # DAG must always provide a ready layer; SCC condensation is acyclic.
        wave = [components[i] for i in ready]
        waves.append(wave)
        following = []
        for i in ready:
            for nxt in outgoing[i]:
                indegree[nxt] -= 1
                if not indegree[nxt]:
                    following.append(nxt)
        ready = following
    return {"affected": sorted(affected), "waves": waves}


def conflicts(left: dict, right: dict) -> list[str]:
    """Return sorted read/write or write/write collisions."""
    lw, rw = set(left.get("writes", [])), set(right.get("writes", []))
    return sorted((lw & (set(right.get("reads", [])) | rw)) | (rw & set(left.get("reads", []))))


def context(dependencies: dict[str, list[str]], seeds: list[str], limit: int) -> list[str]:
    """Choose a deterministic bounded dependency neighborhood around seeds."""
    if limit < 0:
        raise ValueError("limit must be non-negative")
    if limit == 0:
        return []
    reverse = _reverse(dependencies)
    adjacency: dict[str, set[str]] = {n: set(suppliers) for n, suppliers in dependencies.items()}
    for supplier, consumers in reverse.items():
        adjacency.setdefault(supplier, set()).update(consumers)
    chosen: set[str] = set()
    queue = deque(sorted(set(seeds)))
    queued = set(queue)
    while queue and len(chosen) < limit:
        node = queue.popleft()
        chosen.add(node)
        for neighbor in sorted(adjacency.get(node, ())):
            if neighbor not in chosen and neighbor not in queued:
                queued.add(neighbor)
                queue.append(neighbor)
    return sorted(chosen)
