# PyPSI

PyPSI opens a transducer CSV, draws the signals on one time axis, and measures the mean and the maximum inside search regions. Column A is time. Columns B and C are the transducer channels. Columns after C are ignored.

This is version **0.5.0**. Changes in this release are listed in [release-notes-v0.5.0.md](release-notes-v0.5.0.md). Measurement steps are also in the program under **Help → How to measure**.

The left rail lists CSV recordings in a folder you choose. Click a file to open it. Analyze does not change the recording; it writes a new CSV named `{recording} Analyzed {YYYYMMDD_HHMMSS}.csv` next to it. A plus on that file expands to the saved outputs.

PyPSI was previously named Pressure Regions.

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

## Install PyPSI

```powershell
git clone https://github.com/LaingLab/PyPSI.git
cd PyPSI
uv sync
```

`uv sync` creates a `.venv` folder here and installs PyPSI and its libraries. The first run downloads Python 3.14 if this machine does not already have it. That download can take a few minutes.

If `git clone` asks for a password, sign in with GitHub. A personal access token, or `gh auth login` followed by `gh repo clone LaingLab/PyPSI`, both work for this private repository.

An older clone named PressureRegions still updates with `git pull` from that folder. GitHub redirects the previous repository URL.

## Start PyPSI

Double-click `run.bat` in the PyPSI folder.

Or, from that folder in PowerShell:

```powershell
uv run pypsi
```

To open a file immediately:

```powershell
uv run pypsi "C:\path\to\recording.csv"
```

The first launch can take a moment while the environment starts. After that, the window opens on its own.

If double-clicking `run.bat` says that `uv` is not recognized, the shortcut was opened before `uv` was added to the PATH. Open a new PowerShell window, change to the PyPSI folder, and run `uv run pypsi`.

## Update an existing copy

From the PyPSI folder:

```powershell
git pull
uv sync
```

`git pull` brings in the latest code from GitHub. `uv sync` is only needed when dependencies change; it is safe to run every time. After this rename, `uv sync` installs the `pypsi` command.

## Measure

Recorded millivolts are converted to PSI of Wave as:

`PSI = mean mV × (1 / 16 gain) × (1 PSI / k mV)`

`k` is millivolts per PSI from calibration data you insert (**File → Insert calibration**, or the button in Measure). Enter known PSI and the matching transducer millivolts, before the 16× gain. One point is enough; several points set `k` as the slope of mV versus PSI through the origin. You can also load a two-column CSV (PSI, mV). Until you insert data, `k` is 0.51 mV / PSI.

The graph and the cursor stay in millivolts. The **Units** control on the toolbar works like SolidWorks: choose a unit system (Lab, IPS, MMGS, CGS, MKS) or set pressure, length, and time one at a time. Analyze, Copy, Export, spacing, and wave speed follow that choice. Analyze still opens a popup so the results can be millivolts, the selected pressure unit, or both. When pressure is included, the table also reports the `k` that was used.

Each search region has a Channel assignment: Channel A, Channel B, or both. Analyze measures only the assigned transducer.

Moment stamps mark a single sample (one vertical line). Assign each stamp to a transducer channel, pick the two inflection times, and set the spacing between the transducers. Wave speed is spacing / |t1 − t2|, shown in the length and time units selected on the toolbar. Internally the speed is still computed in cm/s from centimeters and seconds.

Times are converted to seconds from the recording unit (milliseconds in the PicoScope CSVs). Analyze writes the stamp times, Δt, spacing, and speed into the results table.

## Typical workflow

1. **File → Open folder** (or **Choose folder**) and pick the directory that holds the PicoScope CSVs. The left rail lists every source recording.
2. Click a CSV in the rail to plot Channel A and Channel B.
3. Insert calibration if `k` is not 0.51 mV / PSI.
4. Add or draw search regions. Set each region’s Channel to A, B, or both.
5. Add or draw moment stamps on the two inflection times. Set the transducer spacing and choose which stamps are T1 and T2. Use the toolbar Units dropdowns if the table should be kPa, inches, seconds, or another system.
6. **Analyze** (Ctrl+Enter). Choose millivolts, PSI, or both. The results table fills, and a new `{recording} Analyzed {YYYYMMDD_HHMMSS}.csv` is written next to the recording.
7. A plus appears on that file in the rail. Expand it and click an output to review it in the table. Copy still writes the visible table for Excel.
8. After the files you need have an Analyzed output, **Compile → Summary data** writes `{folder}/Summary {YYYYMMDD_HHMMSS}.csv`. The first column is File. Each column after that is one analyzed parameter (region, channel, and measure). The top row is those parameter names. Each recording is one row, using that file’s latest Analyzed CSV.

Regions and stamps stay in place when you open another file, and they are remembered the next time you start the program.
