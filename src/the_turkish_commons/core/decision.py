"""Keep/reject decisions returned by processing rules."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

_LABEL = re.compile(r"[a-z][a-z0-9_]*")


def is_valid_label(value: str) -> bool:
    """Return True if ``value`` is a snake_case label.

    Step names and rejection reasons must be labels because they become stats
    keys and directory names.
    """
    return _LABEL.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class Decision:
    """Outcome of a rule for one document.

    A kept document carries no reason. A rejected document always carries a
    snake_case ``reason`` and may carry a free-text ``detail``.
    """

    keep: bool
    reason: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.keep:
            if self.reason is not None or self.detail is not None:
                raise ValueError("a keep decision cannot carry a reason or detail")
        elif self.reason is None or not is_valid_label(self.reason):
            raise ValueError(f"a reject decision needs a snake_case reason, got {self.reason!r}")


KEEP = Decision(keep=True)


def reject(reason: str, detail: str | None = None) -> Decision:
    """Build a reject decision."""
    return Decision(keep=False, reason=reason, detail=detail)


TextRule = Callable[[str], Decision]
"""A rule that decides on a document from its text alone."""
