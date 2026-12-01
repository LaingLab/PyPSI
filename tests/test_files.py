from datetime import datetime
from pathlib import Path

from pressure_regions.files import (
    is_analyzed_output,
    list_outputs_for,
    list_source_csvs,
    make_analyzed_path,
)


def test_analyzed_name_uses_stem_analyzed_and_timestamp(tmp_path: Path) -> None:
    source = tmp_path / "10-190210.csv"
    when = datetime(2026, 12, 1, 14, 30, 52)
    out = make_analyzed_path(source, when)
    assert out.name == "10-190210 Analyzed 20261201_143052.csv"
    assert out.parent == tmp_path
    assert is_analyzed_output(out)
    assert not is_analyzed_output(source)


def test_folder_lists_source_csvs_and_nests_analyzed_outputs(tmp_path: Path) -> None:
    source = tmp_path / "trace.csv"
    other = tmp_path / "second.csv"
    analyzed = tmp_path / "trace Analyzed 20261201_010203.csv"
    notes = tmp_path / "readme.txt"
    source.write_text("Time,Channel A,Channel B\n", encoding="utf-8")
    other.write_text("Time,Channel A,Channel B\n", encoding="utf-8")
    analyzed.write_text("File,Region\n", encoding="utf-8")
    notes.write_text("nope\n", encoding="utf-8")
    sources = list_source_csvs(tmp_path)
    assert [path.name for path in sources] == ["second.csv", "trace.csv"]
    assert list_outputs_for(source) == [analyzed]
    assert list_outputs_for(other) == []
