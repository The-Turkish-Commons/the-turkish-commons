"""Where processed and released documents are stored (decision F2-14).

A processed version and a release hold their documents as
``<root>/<subset>/<source_id>/<counter>_<rank>.parquet``. The top folder is the subset,
which the document's license decides (``core.licenses``); the folder below it is the
source. So one source can be read or downloaded alone, and no folder crosses a license
boundary. There are exactly these two folder levels: everything else (document type,
snapshot, quality flags) is a column. Folder names are plain (``wikipedia_tr``, not
``source_id=wikipedia_tr``), and every row still carries its ``source_id``.
"""

from __future__ import annotations

from pathlib import Path

from the_turkish_commons.core.licenses import Subset

PARQUET_GLOB = "*/*/*.parquet"
"""The data files of a processed version or a release, relative to its root."""


class LayoutError(ValueError):
    """A directory does not hold its Parquet files as ``<subset>/<source_id>/<file>``."""


def parquet_files(root: Path) -> list[Path]:
    """The Parquet files under ``root``, sorted.

    Raises ``LayoutError`` if a Parquet file is anywhere but two folders down (such as
    ``<subset>/<file>``, the layout before decision F2-14), or if a top folder is not a
    subset. Returns an empty list for a directory without Parquet files.
    """
    files = sorted(root.rglob("*.parquet"))
    misplaced = [path for path in files if len(path.relative_to(root).parts) != 3]
    if misplaced:
        example = misplaced[0].relative_to(root)
        raise LayoutError(
            f"{len(misplaced)} Parquet file(s) under {root} are not in <subset>/<source_id>/ "
            f"(e.g. {example})"
        )
    known = {subset.value for subset in Subset}
    unknown = sorted({subset_of(path) for path in files} - known)
    if unknown:
        raise LayoutError(f"unknown subsets under {root}: {', '.join(unknown)}")
    return files


def subset_of(path: Path) -> str:
    """The subset folder of a data file: ``<subset>/<source_id>/<file>``."""
    return path.parent.parent.name


def source_of(path: Path) -> str:
    """The source folder of a data file: ``<subset>/<source_id>/<file>``."""
    return path.parent.name
