"""Three-state fields: a value we trust, a flagged candidate, or nothing heard.

ADR-0003: a field is `absent` only when no token for it was heard at all. If the
speaker said something that might be the value but we cannot commit to it, the
field is `flagged` with a reason code, and the original text is kept so a human
can resolve it. Silent drops are the failure mode this type exists to prevent.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Optional

# Reason codes are a closed set so dashboards and tests can count them.
REASONS = frozenset({
    "competing_values",   # two or more candidate values for one field
    "unit_unresolved",    # a number with a unit we will not convert silently
    "hedged",             # probably / maybe / possibly / likely / approximately / "?"
    "multiple_sites",     # more than one anatomical site for one finding
    "out_of_range",       # parsed, but outside the plausible clinical range
    "asr_low_confidence", # speech engine reported low word confidence
    "low_confidence",     # a model score below the operating threshold
    "no_model",           # detector has no weights loaded
    "invalid_input",      # input could not be decoded
    "negated",            # a value spoken inside a negated or withdrawn statement
    "unattached_value",   # a measurement not attached to any finding
})


class State(str, Enum):
    VALUE = "value"
    FLAGGED = "flagged"
    ABSENT = "absent"


@dataclass(frozen=True)
class Field:
    state: State
    value: Any = None
    reason: Optional[str] = None
    source_text: Optional[str] = None
    candidate: Any = None  # best guess kept for the reviewer, never auto-committed

    def __post_init__(self):
        if self.state is State.VALUE and self.value is None:
            raise ValueError("a VALUE field needs a value")
        if self.state is State.FLAGGED:
            if self.reason not in REASONS:
                raise ValueError(f"unknown reason code: {self.reason!r}")
            if self.value is not None:
                raise ValueError("a FLAGGED field must not carry a committed value")
        if self.state is State.ABSENT and (self.value is not None or self.reason is not None):
            raise ValueError("an ABSENT field carries nothing")

    @property
    def committed(self) -> bool:
        return self.state is State.VALUE

    def to_dict(self) -> dict:
        d = asdict(self)
        d["state"] = self.state.value
        return {k: v for k, v in d.items() if v is not None}


def value(v: Any, source_text: Optional[str] = None) -> Field:
    return Field(State.VALUE, value=v, source_text=source_text)


def flagged(reason: str, source_text: Optional[str] = None, candidate: Any = None) -> Field:
    return Field(State.FLAGGED, reason=reason, source_text=source_text, candidate=candidate)


def absent() -> Field:
    return Field(State.ABSENT)
