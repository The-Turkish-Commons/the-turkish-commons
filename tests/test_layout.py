"""The storage layout of processed versions and releases (decision F2-14)."""

from __future__ import annotations

from pathlib import Path

import pytest

from the_turkish_commons.layout import LayoutError, parquet_files, source_of, subset_of


def touch(root: Path, *parts: str) -> Path:
    path = root.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_parquet_files(tmp_path: Path) -> None:
    assert parquet_files(tmp_path) == []
    wiki = touch(tmp_path, "cc_by_sa", "wikipedia_tr", "000_00000.parquet")
    tatoeba_by = touch(tmp_path, "cc_by", "tatoeba", "000_00000.parquet")
    tatoeba_cc0 = touch(tmp_path, "cc0", "tatoeba", "000_00000.parquet")
    touch(tmp_path, "README.md")
    touch(tmp_path, "rejections", "exact_duplicate.jsonl.gz")
    assert parquet_files(tmp_path) == [tatoeba_cc0, tatoeba_by, wiki]
    assert (subset_of(wiki), source_of(wiki)) == ("cc_by_sa", "wikipedia_tr")


@pytest.mark.parametrize(
    "parts",
    [
        ("cc_by_sa", "000_wikipedia_tr_00000.parquet"),  # the layout before F2-14
        ("x.parquet",),
        ("cc_by_sa", "wikipedia_tr", "2026", "000_00000.parquet"),  # a third folder level
    ],
)
def test_a_file_out_of_the_layout(tmp_path: Path, parts: tuple[str, ...]) -> None:
    touch(tmp_path, "cc_by", "tatoeba", "000_00000.parquet")
    touch(tmp_path, *parts)
    with pytest.raises(LayoutError, match="not in <subset>/<source_id>/"):
        parquet_files(tmp_path)


def test_an_unknown_subset(tmp_path: Path) -> None:
    touch(tmp_path, "cc_by_nc", "kaynak", "000_00000.parquet")
    with pytest.raises(LayoutError, match=r"unknown subsets under .*: cc_by_nc"):
        parquet_files(tmp_path)
