"""Language identification: the text models read, fastText models, the flag mode and runs."""

from __future__ import annotations

import pickle
import random
from pathlib import Path
from typing import Any

import fasttext
import pyarrow.parquet as pq
import pytest

from synthetic import SOURCE_ID, make_record, write_jsonl_gz
from the_turkish_commons import lid
from the_turkish_commons.config import ConfigError, load_config
from the_turkish_commons.core.language import lid_text
from the_turkish_commons.download import file_digest
from the_turkish_commons.lid import FastTextIdentifier
from the_turkish_commons.runner import ModelError, language_settings, run_source

TURKISH_WORDS = ("ağaç", "çiçek", "şehir", "güneş", "yağmur", "dağ", "öğretmen", "kitap", "ışık")
ENGLISH_WORDS = ("tree", "flower", "city", "sun", "rain", "mountain", "teacher", "book", "light")


def test_lid_text() -> None:
    text = (
        "## Tarihçe\n\nKent 1923'te kuruldu.\n\n"
        "| Yıl | Nüfus |\n|---|---|\n| 1923 | 10 |\n\n"
        "1. Birinci madde\n   - İç içe madde\n* Yıldızlı madde\n"
    )
    assert lid_text(text) == (
        "Tarihçe Kent 1923'te kuruldu. Birinci madde İç içe madde Yıldızlı madde"
    )
    assert lid_text("| a | b |\n|---|---|") == "| a | b | |---|---|"  # nothing else: whole text
    assert lid_text("1923 yılında") == "1923 yılında"


def test_lid_text_leaves_out_lists_when_there_is_enough_prose() -> None:
    prose = (
        "Grup 1976 yılında kuruldu ve birçok albüm yayımladı; ilk albümü bütün ülkede çok satıldı."
    )
    text = (
        f"# Grup\n\n{prose} Formül $x^2$ burada.\n\n```sql\nSELECT name FROM albums;\n```\n\n"
        "## Albümler\n\n- Back for the Attack\n"
    )
    assert lid_text(text) == f"{prose} Formül burada."
    # With little prose the list items are kept.
    assert lid_text("# Grup\n\nGrup kuruldu.\n\n- Back for the Attack") == (
        "Grup Grup kuruldu. Back for the Attack"
    )


@pytest.fixture(scope="module")
def model_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A tiny fastText model with GlotLID-style labels, trained on invented sentences."""
    directory = tmp_path_factory.mktemp("model")
    rng = random.Random(7)
    lines = []
    for _ in range(300):
        lines.append("__label__tur_Latn " + " ".join(rng.choices(TURKISH_WORDS, k=8)))
        lines.append("__label__eng_Latn " + " ".join(rng.choices(ENGLISH_WORDS, k=8)))
    train = directory / "train.txt"
    train.write_text("\n".join(lines) + "\n", encoding="utf-8")
    model = fasttext.train_supervised(
        input=str(train), epoch=25, lr=0.5, dim=8, minn=2, maxn=4, thread=1, seed=7, verbose=0
    )
    path = directory / "tiny.bin"
    model.save_model(str(path))
    return path


def identifier(path: Path) -> FastTextIdentifier:
    return FastTextIdentifier(str(path), file_digest(path, "sha256"))


def test_fasttext_identifier(model_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model = identifier(model_file)
    turkish = model.predict("## Başlık\n\nSabah güneş ve yağmur, dağ ve ağaç.\n\n| a | b |")
    assert turkish.lang == "tur_Latn"
    assert turkish.turkish_score == turkish.score > 0.5
    english = model.predict("The teacher read a book about the morning star.")
    assert english.lang == "eng_Latn"
    assert english.turkish_score is not None and english.turkish_score < 0.5
    # Turkish below the labels asked for first: its probability is still reported
    monkeypatch.setattr(lid, "_TOP", 1)
    assert model.predict("The teacher read a book.").turkish_score == pytest.approx(
        english.turkish_score, abs=0.2
    )
    copy = pickle.loads(pickle.dumps(model))
    assert copy == model
    assert copy.predict("Sabah güneş ve yağmur.").lang == "tur_Latn"


def test_url_label_is_renamed(tmp_path: Path) -> None:
    """GlotLID v4 as served since 2026-12-17 has a ``zxx_Url`` label (docs/language.md)."""
    rng = random.Random(3)
    lines = []
    for _ in range(200):
        lines.append("__label__zxx_Url https://example.com/" + "/".join(rng.choices("abcdef", k=4)))
        lines.append("__label__tur_Latn " + " ".join(rng.choices(TURKISH_WORDS, k=8)))
    train = tmp_path / "train.txt"
    train.write_text("\n".join(lines) + "\n", encoding="utf-8")
    model = fasttext.train_supervised(
        input=str(train), epoch=25, lr=0.5, dim=8, minn=2, maxn=4, thread=1, seed=3, verbose=0
    )
    path = tmp_path / "url.bin"
    model.save_model(str(path))
    prediction = identifier(path).predict("https://example.com/a/b/c/d")
    assert prediction.lang == "zxx_Zyyy"
    assert prediction.turkish_score is not None and prediction.turkish_score < 0.5


def run_config(tmp_path: Path, model_file: Path, language: str) -> Path:
    records: list[dict[str, Any]] = [make_record(index) for index in range(4)]
    english = make_record(4)
    english["text"] = "The teacher read a book about the morning star and the city lights."
    write_jsonl_gz(tmp_path / "local" / "docs.jsonl.gz", [*records, english])
    path = tmp_path / "config.toml"
    path.write_text(
        f"""
source = "jsonl"
snapshot = "2026-12-01"
run_id = "run-1"
version = "v0.1-test"

[[inputs]]
path = "local/docs.jsonl.gz"

[source_options]
source_id = "{SOURCE_ID}"

[language]
model = "{model_file}"
{language}
""",
        encoding="utf-8",
    )
    return path


def test_config(tmp_path: Path, model_file: Path) -> None:
    sha256 = file_digest(model_file, "sha256")
    config = load_config(run_config(tmp_path, model_file, f'sha256 = "{sha256}"'))
    assert config.language is not None
    language = config.language
    assert (language.languages, language.min_score, language.mode, language.min_chars) == (
        frozenset({"tur_Latn"}),
        0.0,
        "flag",
        40,
    )
    custom = load_config(run_config(tmp_path, model_file, f'sha256 = "{sha256}"\nmin_chars = 0'))
    assert custom.language is not None
    assert custom.language.min_chars == 0
    assert custom.language.min_turkish is None
    judged = load_config(
        run_config(tmp_path, model_file, f'sha256 = "{sha256}"\nmin_turkish = 0.01')
    )
    assert judged.language is not None
    assert judged.language.min_turkish == 0.01
    for body, message in (
        ("", "missing keys"),
        ('sha256 = "abc"', "64 hexadecimal"),
        (f'sha256 = "{sha256}"\nmode = "keep"', "mode"),
        (f'sha256 = "{sha256}"\nlanguages = ["turkish"]', "languages"),
        (f'sha256 = "{sha256}"\nmin_score = 2', "between 0 and 1"),
        (f'sha256 = "{sha256}"\nmin_chars = -1', "min_chars"),
        (f'sha256 = "{sha256}"\nmin_turkish = 1.5', "min_turkish"),
        (f'sha256 = "{sha256}"\nthreshold = 0.5', "unknown keys"),
    ):
        with pytest.raises(ConfigError, match=message):
            load_config(run_config(tmp_path, model_file, body))


def test_model_is_checked(tmp_path: Path, model_file: Path) -> None:
    wrong = "0" * 64
    with pytest.raises(ModelError, match="SHA-256"):
        language_settings(load_config(run_config(tmp_path, model_file, f'sha256 = "{wrong}"')))
    with pytest.raises(ModelError, match="not found"):
        language_settings(
            load_config(run_config(tmp_path, tmp_path / "missing.bin", f'sha256 = "{wrong}"'))
        )


@pytest.mark.parametrize("mode", ["flag", "drop"])
def test_run(tmp_path: Path, model_file: Path, mode: str) -> None:
    sha256 = file_digest(model_file, "sha256")
    config = load_config(run_config(tmp_path, model_file, f'sha256 = "{sha256}"\nmode = "{mode}"'))
    result = run_source(config)
    rows = [
        row
        for path in sorted(result.processed_dir.glob("*/*/*.parquet"))
        for row in pq.read_table(path).to_pylist()
    ]
    english = [row for row in rows if row["lang"] == "eng_Latn"]
    turkish = [row for row in rows if row["lang"] == "tur_Latn"]
    assert len(turkish) == 4
    assert all(row["lid_score"] == row["lang_score"] > 0.5 for row in turkish)
    if mode == "flag":
        assert len(english) == 1
        assert english[0]["quality_flags"] == ["wrong_language"]
        assert english[0]["lid_score"] < 0.5
    else:
        assert english == []
