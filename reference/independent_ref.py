"""Independent round-based reference, justifications, and closed-model intersection oracle."""
from __future__ import annotations

import itertools
from typing import Iterable, Sequence

from contracts.types import HornRule, Polarity, SignedAtom, SupportState


def independent_horn_closure(
    raw_base: Iterable[SignedAtom],
    raw_rules: Sequence[HornRule],
) -> frozenset[SignedAtom]:
    """Pure set-theoretic least fixed point X_{i+1} = X_i U T_R(X_i)."""
    current: set[SignedAtom] = set(raw_base)
    max_iters = len(raw_rules) + len(current) + 2
    for _ in range(max_iters):
        next_set = set(current)
        for rule in raw_rules:
            if set(rule.premises).issubset(current):
                next_set.add(rule.head)
        if next_set == current:
            return frozenset(current)
        current = next_set
    raise RuntimeError("Independent Horn closure failed to reach fixed point")


def independent_horn_justifications(
    raw_base: Iterable[SignedAtom],
    raw_rules: Sequence[HornRule],
) -> dict[str, list[str]]:
    """Independently compute canonical justifications from raw base atoms and rules."""
    base = set(raw_base)
    closed = independent_horn_closure(base, raw_rules)
    just: dict[SignedAtom, set[str]] = {a: {"BASE"} for a in base}
    for r in raw_rules:
        if set(r.premises).issubset(closed):
            just.setdefault(r.head, set()).add(r.rule_id)
    return {
        a.canonical_key(): sorted(just.get(a, set()))
        for a in sorted(closed, key=lambda x: x.canonical_key())
    }


def independent_horn_model_intersection(
    raw_base: Iterable[SignedAtom],
    raw_rules: Sequence[HornRule],
) -> frozenset[SignedAtom]:
    """Brute-force intersection of all closed models over the small atom universe (<= 14 atoms)."""
    base = set(raw_base)
    universe_set: set[SignedAtom] = set(base)
    for r in raw_rules:
        universe_set.add(r.head)
        universe_set.update(r.premises)
    universe = sorted(universe_set, key=lambda a: a.canonical_key())
    if len(universe) > 14:
        raise ValueError("Model intersection oracle is bounded to <= 14 atoms")

    closed_models: list[set[SignedAtom]] = []
    for r in range(len(base), len(universe) + 1):
        for comb in itertools.combinations(universe, r):
            m = set(comb)
            if not base.issubset(m):
                continue
            if all((rule.head in m) for rule in raw_rules if set(rule.premises).issubset(m)):
                closed_models.append(m)
    if not closed_models:
        return frozenset()
    inter = set(closed_models[0])
    for m in closed_models[1:]:
        inter &= m
    return frozenset(inter)


def independent_support_states(
    raw_base: Iterable[SignedAtom],
    raw_rules: Sequence[HornRule],
    query_base_keys: Iterable[str] | None = None,
) -> dict[str, SupportState]:
    closed = independent_horn_closure(raw_base, raw_rules)
    keys: set[str] = set(query_base_keys) if query_base_keys is not None else set()
    for a in closed:
        keys.add(a.base_key())
    for r in raw_rules:
        keys.add(r.head.base_key())
        for p in r.premises:
            keys.add(p.base_key())

    result: dict[str, SupportState] = {}
    for bk in sorted(keys):
        has_pos = any(a.base_key() == bk and a.polarity == Polarity.POS for a in closed)
        has_neg = any(a.base_key() == bk and a.polarity == Polarity.NEG for a in closed)
        if has_pos and has_neg:
            result[bk] = SupportState.BOTH
        elif has_pos:
            result[bk] = SupportState.POSITIVE_ONLY
        elif has_neg:
            result[bk] = SupportState.NEGATIVE_ONLY
        else:
            result[bk] = SupportState.NONE
    return result
