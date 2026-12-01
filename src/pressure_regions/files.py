"""Folder listing and analyzed-output names for the file rail."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

ANALYZED_PATTERN = re.compile(
    r"^(?P<stem>.+) Analyzed (?P<stamp>\d{8}_\d{6})\.csv$",
    re.IGNORECASE,
)


def is_analyzed_output(path: Path) -> bool:
    return bool(ANALYZED_PATTERN.match(path.name))


def make_analyzed_path(source: Path, when: datetime | None = None) -> Path:
    stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return source.with_name(f"{source.stem} Analyzed {stamp}.csv")


def list_source_csvs(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".csv" and not is_analyzed_output(path)
    ]
    return sorted(files, key=lambda path: path.name.lower())


def list_outputs_for(source: Path) -> list[Path]:
    folder = source.parent
    if not folder.is_dir():
        return []
    prefix = f"{source.stem} Analyzed "
    files = [
        path
        for path in folder.iterdir()
        if path.is_file()
        and path.suffix.lower() == ".csv"
        and path.name.startswith(prefix)
        and is_analyzed_output(path)
    ]
    return sorted(files, key=lambda path: path.name.lower())
