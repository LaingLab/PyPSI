# PyPSI v0.4.0

Pressure Regions is now **PyPSI**. The window title, command, Python package, and GitHub repository use the new name. Saved regions, stamps, and calibration from Pressure Regions are copied into PyPSI on first launch.

## Highlights

### Rename to PyPSI
- The program, Help text, and README now say PyPSI.
- Start with `uv run pypsi` or `run.bat`.
- The Python package is `pypsi` (`src/pypsi`).
- The GitHub repository is https://github.com/LaingLab/PyPSI. The previous PressureRegions URL redirects here.
- Qt settings are stored as LaingLab / PyPSI. If that store is empty, keys are copied from LaingLab / PressureRegions so existing windows, regions, stamps, and calibration carry over.

## Documentation
- README install, start, and update steps use `LaingLab/PyPSI` and `uv run pypsi`.
- **Help → How to measure** matches this release.
- Earlier notes (v0.2.0, v0.3.0) keep the name that shipped then and point to the new repository.

## Files
- `src/pypsi/` — package renamed from `src/pressure_regions/`.
- `pyproject.toml` — project name `pypsi`, script `pypsi`.
- `run.bat` — `uv run pypsi`.
- `README.md` — install and workflow notes.
- `release-notes-v0.4.0.md` — this file.
- Version string: **0.4.0**.

## Requirements / Running

Windows 10 or 11, Git, and uv (Python 3.14):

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
- Tag: **v0.4.0**
- Builds on 0.3.0 (compiled summary CSVs).
- Private repository: https://github.com/LaingLab/PyPSI
