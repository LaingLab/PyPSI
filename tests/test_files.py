from datetime import datetime
from pathlib import Path

from pressure_regions.files import (
    compile_summary_table,
    is_analyzed_output,
    is_summary_output,
    list_latest_outputs,
    list_outputs_for,
    list_source_csvs,
    make_analyzed_path,
    make_summary_path,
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
    older = tmp_path / "trace Analyzed 20261201_000000.csv"
    summary = tmp_path / "Summary 20261201_143052.csv"
    notes = tmp_path / "readme.txt"
    source.write_text("Time,Channel A,Channel B\n", encoding="utf-8")
    other.write_text("Time,Channel A,Channel B\n", encoding="utf-8")
    analyzed.write_text("File,Region\n", encoding="utf-8")
    older.write_text("File,Region\n", encoding="utf-8")
    summary.write_text("File,Peak Channel A Mean (mV)\n", encoding="utf-8")
    notes.write_text("nope\n", encoding="utf-8")
    sources = list_source_csvs(tmp_path)
    assert [path.name for path in sources] == ["second.csv", "trace.csv"]
    assert list_outputs_for(source) == [older, analyzed]
    assert list_outputs_for(other) == []
    assert list_latest_outputs(tmp_path) == [analyzed]
    assert is_summary_output(summary)
    assert not is_summary_output(source)
    assert make_summary_path(tmp_path, datetime(2026, 12, 1, 14, 30, 52)) == summary


def test_compile_summary_is_one_row_per_file_with_parameter_columns(tmp_path: Path) -> None:
    first = tmp_path / "other Analyzed 20261201_010203.csv"
    second = tmp_path / "trace Analyzed 20261201_010204.csv"
    first.write_text(
        "File,Region,Channel,Start (ms),End (ms),Samples,Mean (mV),Max (mV),"
        "Time of max (ms),Wave speed (cm/s)\n"
        "other.csv,Peak,Channel A,0.5,3.5,3,5.333333,10.000000,1.000000,1000.000000\n"
        "other.csv,Peak,Channel B,0.5,3.5,3,4.333333,8.000000,2.000000,1000.000000\n",
        encoding="utf-8-sig",
    )
    second.write_text(
        "File,Region,Channel,Start (ms),End (ms),Samples,Mean (mV),Max (mV),"
        "Time of max (ms),Wave speed (cm/s)\n"
        "trace.csv,Peak,Channel A,0.5,3.5,3,1.000000,2.000000,1.000000,\n"
        "trace.csv,Peak,Channel B,0.5,3.5,3,3.000000,4.000000,2.000000,\n",
        encoding="utf-8-sig",
    )
    headers, matrix = compile_summary_table([first, second])
    assert headers[0] == "File"
    assert headers[1:] == [
        "Peak Channel A Mean (mV)",
        "Peak Channel A Max (mV)",
        "Peak Channel A Time of max (ms)",
        "Wave speed (cm/s)",
        "Peak Channel B Mean (mV)",
        "Peak Channel B Max (mV)",
        "Peak Channel B Time of max (ms)",
    ]
    assert matrix[0][0] == "other.csv"
    assert matrix[1][0] == "trace.csv"
    file_col = {header: index for index, header in enumerate(headers)}
    assert matrix[0][file_col["Peak Channel A Mean (mV)"]] == "5.333333"
    assert matrix[0][file_col["Peak Channel B Max (mV)"]] == "8.000000"
    assert matrix[0][file_col["Wave speed (cm/s)"]] == "1000.000000"
    assert matrix[1][file_col["Peak Channel A Mean (mV)"]] == "1.000000"
    assert matrix[1][file_col["Wave speed (cm/s)"]] == ""
