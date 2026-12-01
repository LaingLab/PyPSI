# Pressure Regions v0.2.0

This program is now named **PyPSI**. The repository is https://github.com/LaingLab/PyPSI.

Search regions now convert millivolts to PSI of Wave from your calibration, assign a transducer channel, and sit beside moment stamps that measure wave speed. A left file rail opens recordings from a folder, and Analyze writes a timestamped CSV next to the source.

## Highlights

### PSI of Wave from calibration
- Recorded millivolts convert as `PSI = mV × (1 / 16 gain) × (1 PSI / k mV)`.
- The 16× amplifier gain is fixed. `k` is millivolts per PSI from **File → Insert calibration** (also a button in Measure).
- Enter known PSI and the matching transducer millivolts (before gain). One point is enough. Several points set `k` as the slope of mV versus PSI through the origin. A two-column CSV (PSI, mV) can be loaded.
- Until you insert data, `k` is 0.51 mV / PSI.
- The graph and the cursor stay in millivolts.

### Analyze output units
- Analyze opens a popup: millivolts, PSI, or both.
- That choice applies to the results table, Copy, and Export.
- When PSI is included, the table also reports the `k` that was used.

### Channel per search region
- Each region has a Channel assignment: Channel A, Channel B, or both.
- Analyze measures only the assigned transducer.

### Moment stamps and wave speed
- A moment stamp is a single sample (one dashed vertical line), the same idea as one edge of a region with no width.
- Assign each stamp to Channel A or Channel B. Pick the two inflection times and the spacing between the transducers in centimeters.
- Wave speed is `spacing (cm) / |t1 − t2| (s)`. Times are converted to seconds from the recording unit (milliseconds in PicoScope CSVs).
- Analyze writes T1, T2, Δt, spacing, and speed into the results table. Analyze can run with stamps only.

### File rail and timestamped outputs
- **File → Open folder** lists every source CSV in that directory on the left rail. Click a file to plot it.
- Analyze does not change the recording. It writes `{recording} Analyzed {YYYYMMDD_HHMMSS}.csv` next to the source.
- A plus appears on a file that has outputs. Expand the tree and click an analyzed CSV to show it in the results table.

## Documentation
- README covers install (Git, uv, `uv sync`, `run.bat`), update (`git pull`), calibration, stamps, the file rail, and the typical workflow.
- **Help → How to measure** in the program matches this release.

## Files
- `src/pressure_regions/gui.py` — calibration dialog, output-units popup, region channel, moment stamps, wave speed, left file rail, auto-save of analyzed CSVs.
- `src/pressure_regions/measure.py` — millivolt-to-PSI conversion, calibration slope, wave speed.
- `src/pressure_regions/io_csv.py` — time-to-seconds for wave speed.
- `src/pressure_regions/files.py` — source vs analyzed CSV names and folder listing.
- `tests/test_gui.py`, `tests/test_io_and_measure.py`, `tests/test_files.py` — calibration, PSI, stamps, file rail.
- `README.md` — install and workflow notes.
- `release-notes-v0.2.0.md` — this file.
- Version string: **0.2.0**.

## Requirements / Running

Unchanged from 0.1.0. Windows 10 or 11, Git, and uv (Python 3.14):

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
- Tag: **v0.2.0**
- Builds on 0.1.0 (plot transducer CSVs and measure mean/max inside search regions).
- This release shipped under the name Pressure Regions.
- Current repository: https://github.com/LaingLab/PyPSI
