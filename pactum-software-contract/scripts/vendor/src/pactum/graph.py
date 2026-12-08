"""Mandatory dependencies only; no interpretation or temporal decisions."""
from .model import dependencies

def closure(events, roots):
    found, pending = set(), list(roots)
    while pending:
        k = pending.pop()
        if k not in found:
            found.add(k)
            pending.extend(dependencies(events[k]) - found)
    return found

def components(events, nodes):
    """Tarjan SCC over unresolved, conjunctive prerequisites."""
    counter = 0
    indexes, low, stack, active, groups = {}, {}, [], set(), []
    def visit(k):
        nonlocal counter
        indexes[k] = low[k] = counter
        counter += 1
        stack.append(k)
        active.add(k)
        for d in sorted(dependencies(events[k]) & nodes):
            if d not in indexes:
                visit(d)
                low[k] = min(low[k], low[d])
            elif d in active:
                low[k] = min(low[k], indexes[d])
        if low[k] == indexes[k]:
            group = set()
            while True:
                d = stack.pop()
                active.remove(d)
                group.add(d)
                if d == k:
                    break
            groups.append(frozenset(group))
    for k in sorted(nodes):
        if k not in indexes:
            visit(k)
    return sorted(groups,key=lambda g:tuple(sorted(g)))

def cyclic_components(events, nodes):
    return [g for g in components(events,nodes)
            if len(g)>1 or any(k in dependencies(events[k]) for k in g)]
