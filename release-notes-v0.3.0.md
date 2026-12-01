# Pressure Regions v0.3.0

This program is now named **PyPSI**. The repository is https://github.com/LaingLab/PyPSI.

Compile summary data from every analyzed recording in the open folder into one CSV. The first column is the file name. Each column after that is one analyzed parameter. The top row is those parameter names.

## Highlights

### Compile → Summary data
- A **Compile** menu on the menu bar writes `{folder}/Summary {YYYYMMDD_HHMMSS}.csv`.
- Each recording that has an Analyzed output becomes one row. The latest Analyzed CSV for that file is used.
- Column 1 is **File**. Later columns are parameter names such as `Peak Channel A Mean (mV)`, `Peak Channel A Max (PSI)`, and `Wave speed (cm/s)`.
- Wave speed and millivolts-per-PSI appear once per file. Region and channel measures are prefixed with the region and channel names.
- Recordings with no Analyzed output are skipped. The results table shows the summary after it is written.
- Summary CSVs stay out of the left-rail recording list.

## Documentation
- README workflow step 8 describes Compile → Summary data.
- **Help → How to measure** mentions the Compile menu.

## Files
- `src/pressure_regions/files.py` — summary names, latest-output listing, wide-table compile.
- `src/pressure_regions/gui.py` — Compile menu and summary table display.
- `tests/test_files.py`, `tests/test_gui.py` — compile and rail exclusion.
- `README.md` — install and workflow notes.
- `release-notes-v0.3.0.md` — this file.
- Version string: **0.3.0**.

## Requirements / Running

Unchanged from 0.2.0. Windows 10 or 11, Git, and uv (Python 3.14):

```powershell
git clone https://github.com/LaingLab/PyPSI.git
cd PyPSI
uv sync
uv run pypsi
```

An existing Git clone updates with:

```powershell
git pull
uv sync
```

Double-click `run.bat` in the PyPSI folder to start.

## Notes
- Tag: **v0.3.0**
- Builds on 0.2.0 (PSI, calibration, region channels, moment stamps, file rail).
- This release shipped under the name Pressure Regions.
- Current repository: https://github.com/LaingLab/PyPSI
