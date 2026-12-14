"""Text transforms: functions that rewrite text and report what they changed."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from the_turkish_commons.core.decision import is_valid_label


@dataclass(frozen=True, slots=True)
class Transformed:
    """Result of a transform.

    ``changes`` maps a snake_case label to how many times that kind of change
    was made, e.g. ``{"email": 2}``. Labels with a zero count are left out, so
    an empty mapping means the text is unchanged.
    """

    text: str
    changes: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for label, count in self.changes.items():
            if not is_valid_label(label):
                raise ValueError(f"change labels must be snake_case, got {label!r}")
            if count <= 0:
                raise ValueError(f"change counts must be positive, got {label}={count}")


TextTransform = Callable[[str], Transformed]
"""A function that rewrites a document's text."""
