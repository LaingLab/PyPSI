"""Folder listing and analyzed-output names for the file rail."""

from __future__ import annotations

import csv
import re
from datetime import datetime
from io import StringIO
from pathlib import Path

ANALYZED_PATTERN = re.compile(
    r"^(?P<stem>.+) Analyzed (?P<stamp>\d{8}_\d{6})\.csv$",
    re.IGNORECASE,
)
SUMMARY_PATTERN = re.compile(
    r"^Summary (?P<stamp>\d{8}_\d{6})\.csv$",
    re.IGNORECASE,
)

_IDENTITY_COLUMNS = {"file", "region", "channel"}
_SKIP_NAMES = ("start", "end", "samples")
_FILE_LEVEL_NAMES = (
    "mv / psi",
    "t1 stamp",
    "t1 time",
    "t2 stamp",
    "t2 time",
    "spacing",
    "wave speed",
)


def is_analyzed_output(path: Path) -> bool:
    return bool(ANALYZED_PATTERN.match(path.name))


def is_summary_output(path: Path) -> bool:
    return bool(SUMMARY_PATTERN.match(path.name))


def make_analyzed_path(source: Path, when: datetime | None = None) -> Path:
    stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return source.with_name(f"{source.stem} Analyzed {stamp}.csv")


def make_summary_path(folder: Path, when: datetime | None = None) -> Path:
    stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return folder / f"Summary {stamp}.csv"


def list_source_csvs(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if path.is_file()
        and path.suffix.lower() == ".csv"
        and not is_analyzed_output(path)
        and not is_summary_output(path)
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


def latest_output_for(source: Path) -> Path | None:
    outputs = list_outputs_for(source)
    return outputs[-1] if outputs else None


def list_latest_outputs(folder: Path) -> list[Path]:
    return [
        output
        for source in list_source_csvs(folder)
        if (output := latest_output_for(source)) is not None
    ]


def compile_summary_table(outputs: list[Path]) -> tuple[list[str], list[list[str]]]:
    """One row per analyzed recording; columns are File then each parameter."""
    headers: list[str] = ["File"]
    seen = {"File"}
    rows: list[dict[str, str]] = []
    for path in outputs:
        file_name, values = _summary_row_from_analyzed(path)
        rows.append({"File": file_name, **values})
        for key in values:
            if key not in seen:
                headers.append(key)
                seen.add(key)
    matrix = [[row.get(header, "") for header in headers] for row in rows]
    return headers, matrix


def _summary_row_from_analyzed(path: Path) -> tuple[str, dict[str, str]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return _source_name_from_analyzed(path), {}
    table = list(csv.reader(StringIO(text)))
    if not table:
        return _source_name_from_analyzed(path), {}
    headers = [cell.strip() for cell in table[0]]
    kinds = [_column_kind(header) for header in headers]
    values: dict[str, str] = {}
    file_name = _source_name_from_analyzed(path)
    for raw in table[1:]:
        if not raw or all(not cell.strip() for cell in raw):
            continue
        cells = list(raw) + [""] * max(0, len(headers) - len(raw))
        lookup = {
            headers[index]: cells[index].strip()
            for index in range(len(headers))
        }
        if lookup.get("File"):
            file_name = lookup["File"]
        region = lookup.get("Region", "")
        channel = lookup.get("Channel", "")
        for header, kind, cell in zip(headers, kinds, cells, strict=False):
            if kind in {"identity", "skip"}:
                continue
            if kind == "file" or not region or not channel:
                key = header
            else:
                key = f"{region} {channel} {header}"
            text_value = cell.strip()
            if key not in values or not values[key]:
                values[key] = text_value
    return file_name, values


def _source_name_from_analyzed(path: Path) -> str:
    match = ANALYZED_PATTERN.match(path.name)
    if match:
        return f"{match.group('stem')}.csv"
    return path.name


def _column_kind(header: str) -> str:
    key = header.strip().lower()
    if key in _IDENTITY_COLUMNS:
        return "identity"
    if any(key == name or key.startswith(f"{name} (") for name in _SKIP_NAMES):
        return "skip"
    if _is_file_level(key):
        return "file"
    return "measure"


def _is_file_level(key: str) -> bool:
    if key.startswith("δt") or key.startswith("Δt") or key.startswith("dt ("):
        return True
    return any(key == name or key.startswith(f"{name} (") for name in _FILE_LEVEL_NAMES)
