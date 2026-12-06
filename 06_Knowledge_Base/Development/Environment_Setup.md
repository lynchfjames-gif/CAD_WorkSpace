# Windows environment setup

The verified working interpreter is Windows x64 CPython 3.12.2 in the existing
workspace `.venv`. Local checks passed with CadQuery 2.8.0, cadquery-ocp
7.9.3.1.1, NumPy 2.5.5, pytest 9.2.0 and the optional OCP VSCode client 4.4.0.
The working environment uses pip 26.3. Each lock lists exact versions drawn from
installed metadata and the active Windows CPython 3.12 dependency graph.

| File | Role |
|---|---|
| [requirements.txt](../../requirements.txt) | Direct headless runtime dependencies for geometry and inspection |
| [requirements-dev.txt](../../requirements-dev.txt) | Runtime plus pytest |
| [requirements-preview.txt](../../requirements-preview.txt) | Development plus the opt-in OCP VSCode client |
| [requirements-lock.txt](../../requirements-lock.txt) | Exact headless development versions for all 49 relevant packages |
| [requirements-preview-lock.txt](../../requirements-preview-lock.txt) | Exact preview and development versions for all 73 relevant packages |

CadQuery supplies the CAD stack and several dependencies used internally by
that distribution. The separately installed `ocp-vscode` client belongs to the
preview profile. A live viewer is needed only for the selected live-viewer tests.
Git is a development tool and pip is supplied by the virtual environment.

## Existing environment checks

Run from the workspace root.

```powershell
$cadPython = '.\.venv\Scripts\python.exe'
& $cadPython -B -m pip check
& $cadPython -B 05_Tools/environment_check.py --profile core
& $cadPython -B 05_Tools/environment_check.py --profile development
& $cadPython -B -m pytest -q
```

Core checks the interpreter, virtual environment, repository layout and schemas,
package consistency, and actual CadQuery/OCP geometry. Development also
requires pytest and Git. Preview checks the optional client and probes a TCP
listener only when given `--port`. Drawings, dashboard and all report future
capabilities as incomplete. FreeCAD and OpenSCAD detection uses PATH.
Use `--output <directory>` to save uniquely named JSON and Markdown reports.
Local reports include the interpreter path.

## Clean verification commands

The separately approved clean verification used
`%TEMP%\cad-workspace-b-clean` with one isolated environment per lock and a
temporary copy of the authorized source. The base interpreter was the
workspace Python 3.12.2. The wheel index and downloads used public HTTPS from
`pypi.org` and `files.pythonhosted.org`. Each environment used bootstrap pip
24.0, matched every lock entry, and passed `pip check`. The only distribution
outside each project lock was bootstrap pip. The working `.venv` retained its
installed package versions.

```powershell
$cadPython = '.\.venv\Scripts\python.exe'
$cadCleanRoot = Join-Path $env:TEMP 'cad-workspace-b-clean'
if (Test-Path -LiteralPath $cadCleanRoot) { throw 'Clean root already exists' }
$cadHeadless = Join-Path $cadCleanRoot 'headless'
$cadPreview = Join-Path $cadCleanRoot 'preview'
& $cadPython -B -m venv $cadHeadless
if ($LASTEXITCODE) { throw 'Headless venv creation failed' }
& $cadPython -B -m venv $cadPreview
if ($LASTEXITCODE) { throw 'Preview venv creation failed' }
$cadHeadlessPython = Join-Path $cadHeadless 'Scripts\python.exe'
$cadPreviewPython = Join-Path $cadPreview 'Scripts\python.exe'
$env:PIP_CONFIG_FILE = 'NUL'
& $cadHeadlessPython -B -m pip --isolated --disable-pip-version-check install --no-cache-dir --no-deps --only-binary=:all: --index-url https://pypi.org/simple -r requirements-lock.txt
if ($LASTEXITCODE) { throw 'Headless lock installation failed' }
& $cadPreviewPython -B -m pip --isolated --disable-pip-version-check install --no-cache-dir --no-deps --only-binary=:all: --index-url https://pypi.org/simple -r requirements-preview-lock.txt
if ($LASTEXITCODE) { throw 'Preview lock installation failed' }
```

For each isolated interpreter, record Python and pip versions, run `pip
check`, compare installed distributions with the corresponding lock, and run
the portable suite in the evidence-free snapshot. Run core diagnostics with
each interpreter and preview diagnostics without a port in the preview
environment. Verify the headless environment cannot import `ocp_vscode`.
Clean verification uses the Windows wheels exclusively and preserves the
workspace `.venv`.

## Local CI verification

The [CAD workflow](../../.github/workflows/cad-ci.yml) selects a hosted Windows
2025 x64 runner with Python 3.12.2. It installs the headless lock in a temporary
virtual environment, checks dependency consistency, runs portable pytest, and
collects JUnit XML and two sanitized core diagnostic reports. The environment
reports contain selected readiness checks and measurements. The workflow
uses 14-day retention for the three report files. See the
[development tracker](Development_Tracker.md) for local verification and the
remaining hosted acceptance gate.
