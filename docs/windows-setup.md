# Windows setup

The full instructions (install, launch, stop, manual acceptance test) are in the [README](../README.md#windows-quick-start). In short:

1. Install Python 3.11 or newer from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
2. Get the project folder (ZIP download or `git clone`).
3. Double-click `start.bat`.

`start.bat` creates a private `.venv` folder inside the project, installs the dependencies once (internet needed), runs `run.py`, and opens the browser at http://127.0.0.1:8000. No administrator rights, accounts, database or external hosting are involved.

If you prefer a terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe run.py
```

These commands call the virtual environment's Python directly, so PowerShell activation and execution-policy changes are not necessary.
