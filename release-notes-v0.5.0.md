# PyPSI v0.5.0

A SolidWorks-style Units control on the toolbar sets pressure, length, and time for Analyze, Copy, Export, spacing, and wave speed. The analysis pane on the right can be dragged wider and taller.

## Highlights

### Units on the toolbar
- The top panel has a unit-system dropdown (Lab, IPS, MMGS, CGS, MKS) plus pressure, length, and time combos. **Units** on the menu bar has the same choices.
- **Lab** is PSI, cm, and milliseconds (the previous default). **IPS** is PSI, inches, and seconds. **MMGS** is kPa, mm, and seconds. **CGS** is kPa, cm, and seconds. **MKS** is Pa, m, and seconds.
- Pressure can be PSI, kPa, MPa, Pa, bar, atm, or mmHg. Length can be mm, cm, m, or in. Time can be µs, ms, or s.
- The graph stays in recorded millivolts and file time. Analyze, Copy, Export, region and stamp times, spacing, and wave speed follow the selected units. Wave speed is length per second (cm/s, in/s, …).
- Calibration stays in PSI (mV / PSI). The last unit choices are remembered.

### Analysis pane size
- Drag the splitter between the plot and the right pane to make analysis **wider**.
- Drag the splitter above the results table to make analysis **taller**. Region and stamp lists scroll if they need less room.
- The Analyze popup has a size grip so that window can grow in both directions.

## Documentation
- README describes the Units toolbar and the typical workflow step for choosing units.
- **Help → How to measure** matches this release.

## Files
- `src/pypsi/units.py` — unit systems and conversions from PSI, cm, and file time.
- `src/pypsi/gui.py` — toolbar Units control, display conversion, vertical splitter on the analysis pane.
- `tests/test_units.py`, `tests/test_gui.py` — conversions, toolbar units, pane resize.
- `README.md` — install and workflow notes.
- `release-notes-v0.5.0.md` — this file.
- Version string: **0.5.0**.

## Requirements / Running

Unchanged from 0.4.0. Windows 10 or 11, Git, and uv (Python 3.14):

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
- Tag: **v0.5.0**
- Builds on 0.4.0 (rename to PyPSI).
- Private repository: https://github.com/LaingLab/PyPSI
