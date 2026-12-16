"""A0 full positive Horn closure recomputation engine.

Computes the least fixed point:
    X_0 = B
    X_{i+1} = X_i U { h | (P -> h) in R, P subseteq X_i }
over a finite universe of signed atoms.
Conflict (both POS and NEG derived for the same base atom) is represented as
SupportState.BOTH without logical explosion (ex falso quodlibet is NOT applied).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from contracts.types import HornRule, Polarity, SignedAtom, SupportState


@dataclass(frozen=True, slots=True)
class ClosureResult:
    derived: frozenset[SignedAtom]
    base_atoms: frozenset[SignedAtom]
    justifications: Mapping[SignedAtom, tuple[str, ...]]
    support_states: Mapping[str, SupportState]
    rounds: int


def support_state_for(base_key: str, derived: frozenset[SignedAtom]) -> SupportState:
    has_pos = any(a.base_key() == base_key and a.polarity == Polarity.POS for a in derived)
    has_neg = any(a.base_key() == base_key and a.polarity == Polarity.NEG for a in derived)
    if has_pos and has_neg:
        return SupportState.BOTH
    if has_pos:
        return SupportState.POSITIVE_ONLY
    if has_neg:
        return SupportState.NEGATIVE_ONLY
    return SupportState.NONE


def compute_horn_closure(
    base_atoms: Iterable[SignedAtom],
    rules: Iterable[HornRule],
) -> ClosureResult:
    base_set = frozenset(base_atoms)
    rule_list = tuple(rules)

    # Index rules by premise for deterministic A0 recomputation
    known: set[SignedAtom] = set(base_set)
    justifications: dict[SignedAtom, list[str]] = {a: ["BASE"] for a in base_set}

    rounds = 0
    while True:
        rounds += 1
        added: list[tuple[SignedAtom, str]] = []
        for rule in rule_list:
            if all(p in known for p in rule.premises):
                if rule.head not in known:
                    added.append((rule.head, rule.rule_id))
                else:
                    if rule.rule_id not in justifications[rule.head]:
                        justifications[rule.head].append(rule.rule_id)
        if not added:
            break
        for head, rid in added:
            known.add(head)
            justifications.setdefault(head, [])
            if rid not in justifications[head]:
                justifications[head].append(rid)

    derived_frozen = frozenset(known)
    # Build support_states for all base_keys present in derived or rules
    all_base_keys: set[str] = {a.base_key() for a in derived_frozen}
    for r in rule_list:
        all_base_keys.add(r.head.base_key())
        for p in r.premises:
            all_base_keys.add(p.base_key())

    pos_keys = {a.base_key() for a in derived_frozen if a.polarity == Polarity.POS}
    neg_keys = {a.base_key() for a in derived_frozen if a.polarity == Polarity.NEG}

    states: dict[str, SupportState] = {}
    for bk in sorted(all_base_keys):
        p = bk in pos_keys
        n = bk in neg_keys
        if p and n:
            states[bk] = SupportState.BOTH
        elif p:
            states[bk] = SupportState.POSITIVE_ONLY
        elif n:
            states[bk] = SupportState.NEGATIVE_ONLY
        else:
            states[bk] = SupportState.NONE

    frozen_just = {a: tuple(sorted(set(j))) for a, j in justifications.items()}
    return ClosureResult(
        derived=derived_frozen,
        base_atoms=base_set,
        justifications=frozen_just,
        support_states=states,
        rounds=rounds,
    )
