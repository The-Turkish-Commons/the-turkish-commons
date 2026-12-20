"""fastText language identification models, such as GlotLID, for the language step.

See ``docs/language.md``. The model file is not part of the repository: a run names
it with its SHA-256, which the runner checks before the run starts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from the_turkish_commons.core.language import TURKISH, LanguagePrediction, lid_text

_PREFIX = "__label__"
_TOP = 10
"""Labels asked for first; the full distribution only when Turkish is not among them."""

_RENAMED = {"zxx_Url": "zxx_Zyyy"}
"""Labels that are not ``<ISO 639-3>_<ISO 15924>``: the GlotLID v4 file served since 2026-12-17
labels URLs ``zxx_Url``, recorded as ``zxx_Zyyy`` (no language, undetermined script)."""

_MODELS: dict[str, Any] = {}
"""Loaded models by path, one per process."""


@dataclass(frozen=True)
class FastTextIdentifier:
    """A fastText model whose labels are ``__label__<lang>_<Script>`` (GlotLID's are).

    The model reads ``lid_text(text)``: the prose of the document on one line. The
    prediction carries the most likely language and its probability, and the
    probability of Turkish, which is always reported. The model is loaded on first
    use in each process; ``model_path`` and ``sha256`` are what the manifest records.
    """

    model_path: str
    sha256: str

    def predict(self, text: str) -> LanguagePrediction:
        model = _load(self.model_path)
        line = lid_text(text)
        labels, probs = model.predict(line, k=_TOP)
        top = _label(labels[0]), float(probs[0])
        scores = {_label(label): float(prob) for label, prob in zip(labels, probs, strict=True)}
        turkish = scores.get(TURKISH)
        if turkish is None:
            labels, probs = model.predict(line, k=-1)
            everything = {_label(label): float(p) for label, p in zip(labels, probs, strict=True)}
            turkish = everything.get(TURKISH, 0.0)
        return LanguagePrediction(
            lang=top[0], score=_probability(top[1]), turkish_score=_probability(turkish)
        )


def _label(raw: str) -> str:
    label = raw.removeprefix(_PREFIX)
    return _RENAMED.get(label, label)


def _load(path: str) -> Any:
    model = _MODELS.get(path)
    if model is None:
        import fasttext  # here, not at the top: loading the package is slow and rarely needed

        model = _MODELS[path] = fasttext.load_model(path)
    return model


def _probability(value: float) -> float:
    """fastText probabilities can exceed 1 by rounding (e.g. 1.00001)."""
    return min(max(value, 0.0), 1.0)
