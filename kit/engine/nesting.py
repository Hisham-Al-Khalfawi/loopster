"""Nested steps (OWNER-UX § 6h): the parent of a step id, for display only.

A step's parent is the longest OTHER step id of the same program that is a proper prefix of its id, where the
character after the prefix is a letter, or the prefix itself ends in a letter: `S028a` and `S028dx` are children of
`S028`, `S013y1` is a child of `S013y` (a child of `S013`), `S0281` is not a child of `S028`. Ids without a parent
stay top-level. It agrees with `deps.py` `_dx_base` (`S028dx` is a child of `S028`). Execution order and dependency
edges do not change. The page has the same rule in `kit/web/nest.js`; both are tested on
`kit/web/tests/nesting_cases.json`.
"""


def _nests(prefix, sid):
    if len(prefix) >= len(sid) or not sid.startswith(prefix):
        return False
    return sid[len(prefix)].isalpha() or prefix[-1:].isalpha()


def parent_of(sid, ids):
    """The parent id of `sid` among `ids` (any iterable of the program's step ids), else None."""
    best = None
    for p in ids:
        if p != sid and _nests(p, sid) and (best is None or len(p) > len(best)):
            best = p
    return best


def parents(ids):
    """{id: parent id or None} for every id of one program (ids in file order)."""
    ids = list(dict.fromkeys(ids))
    have = set(ids)
    out = {}
    for sid in ids:
        out[sid] = None
        for n in range(len(sid) - 1, 0, -1):   # longest prefix first
            p = sid[:n]
            if p in have and _nests(p, sid):
                out[sid] = p
                break
    return out


def path(sid, par):
    """[root, …, sid]: the ancestors of `sid` (from `parents`) and the id itself."""
    out, seen = [sid], {sid}
    p = par.get(sid)
    while p and p not in seen:
        out.insert(0, p)
        seen.add(p)
        p = par.get(p)
    return out


def path_text(sid, par):
    """`S013 › S013y › S013y1` (just the id when it has no parent)."""
    return " › ".join(path(sid, par))


def depth(sid, par):
    return len(path(sid, par)) - 1


def children(par):
    """{parent id: [child ids in file order]} (only parents that have children)."""
    out = {}
    for sid, p in par.items():
        if p:
            out.setdefault(p, []).append(sid)
    return out
