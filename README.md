# Pressure Regions

Pressure Regions opens a transducer CSV, draws the signals on one time axis, and measures the mean and the maximum inside search regions. Column A is time. Columns B and C are the transducer channels. Columns after C are ignored.

This is version 0.1.0. Measurement steps are in the program under Help, How to measure.

Opening a recording does not modify that file. Export writes a new CSV of the results.

## Requirements

- Windows 10 or 11
- [Git for Windows](https://git-scm.com/download/win)
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.14 when it is missing

A GitHub account with access to the private LaingLab organization is required to clone this repository.

## Install uv

Open PowerShell and run:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close that window and open a new one so `uv` is on the PATH. Check it with:

```powershell
uv --version
```

## Install Pressure Regions

```powershell
git clone https://github.com/LaingLab/PressureRegions.git
cd PressureRegions
uv sync
```

`uv sync` creates a `.venv` folder here and installs Pressure Regions and its libraries. The first run downloads Python 3.14 if this machine does not already have it. That download can take a few minutes.

If `git clone` asks for a password, sign in with GitHub. A personal access token, or `gh auth login` followed by `gh repo clone LaingLab/PressureRegions`, both work for this private repository.

## Start Pressure Regions

Double-click `run.bat` in the PressureRegions folder.

Or, from that folder in PowerShell:

```powershell
uv run pressure-regions
```

To open a file immediately:

```powershell
uv run pressure-regions "C:\path\to\recording.csv"
```

The first launch can take a moment while the environment starts. After that, the window opens on its own.

If double-clicking `run.bat` says that `uv` is not recognized, the shortcut was opened before `uv` was added to the PATH. Open a new PowerShell window, change to the PressureRegions folder, and run `uv run pressure-regions`.

## Update an existing copy

From the PressureRegions folder:

```powershell
git pull
uv sync
```
