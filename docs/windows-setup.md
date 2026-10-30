# Windows setup

## Prerequisites

- Windows with Python 3.11 or newer installed.
- Access to this private GitHub repository.
- A terminal such as PowerShell or Command Prompt.

Check Python:

```powershell
py --version
```

If the Python launcher `py` is not available, use `python` instead and confirm it is Python 3.11 or newer.

## Obtain the project

If Git is installed:

```powershell
git clone https://github.com/geraldfraas/nebraska-bill-packet.git
cd nebraska-bill-packet
```

Authenticate through GitHub's normal sign-in flow if prompted. Do not paste passwords or tokens into chat or commit them to the repository.

Alternatively, sign in to GitHub, open the repository, choose **Code > Download ZIP**, extract it, and open a terminal in the extracted folder that contains `pyproject.toml`. Git is not required for the ZIP approach.

## Prepare the environment

From the project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

These commands call the virtual environment's Python directly, so PowerShell activation and execution-policy changes are not necessary.

## What works at this stage

This commit establishes the package structure and development dependencies only. There is not yet a `run.py`, a running API, an interface, a scraper, a PDF merger, or a populated test suite.

When implementation is complete, the intended launch command will be:

```powershell
.\.venv\Scripts\python.exe run.py
```

**Do not run that command yet: the launcher does not exist in this scaffold.** The intended browser address is `http://127.0.0.1:8000`. The server will bind to loopback only by default, not expose itself to the network.

To check the scaffold's Python formatting and syntax rules after dependency installation:

```powershell
.\.venv\Scripts\python.exe -m ruff check backend
```

A successful lint check is not a feature or integration test. Windows execution and the complete packet workflow still need to be tested after implementation.
