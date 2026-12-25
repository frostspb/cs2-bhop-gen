# BhopLauncher

WPF launcher for the `cs2-bhop-gen` map generator (Windows, .NET 8, no third-party runtime packages).

## Layout

- `BhopLauncher.sln` - solution (main app + tests)
- `Directory.Build.props` - shared language/nullable/analyzer settings (`latest-all`, warnings as errors)
- `src/BhopLauncher/` - WPF app
  - `App.xaml`, `MainWindow.xaml` - UI (Russian labels), code-behind is glue only
  - `Launcher/MapRequest.cs` - immutable map request, validation, `gen`/`compile`/`all` argument lists
  - `Launcher/PythonResolver.cs`, `PythonLocation.cs` - embedded Python first, repo `.venv` fallback
  - `Launcher/ProcessRunner.cs` - merged stdout/stderr, process-tree kill on cancellation
  - `Launcher/Cs2Locator.cs`, `Cs2Launcher.cs` - CS2 paths, local launch (no Steam Workshop)
  - `Launcher/VpkCleaner.cs` - removes `bhop_*.vpk` from addon and `game\csgo\maps`
  - `Launcher/MainViewModel.cs`, `RelayCommand.cs` - WPF-free MVVM state and commands
- `tests/BhopLauncher.Tests/` - xUnit tests (the only project with NuGet packages)

## Build and test

```powershell
dotnet build launcher\BhopLauncher.sln -c Debug --nologo -v q
dotnet test launcher\BhopLauncher.sln --nologo -v q
```

## Packaging

Run `.\scripts\package_launcher.ps1` from the repository root; add `-SelfContained` for a
single-file exe with the .NET runtime (~177 MB instead of ~23 MB).

The script publishes into `launcher\dist\`, unpacks the pinned embeddable Python 3.12.10
(SHA256 verified) into `dist\python\`, copies `src\bhop_gen` into `dist\bhop_gen\` and adds `..`
to `python312._pth` (the embeddable runtime ignores `PYTHONPATH`; the `._pth` file is the only
import configuration). It ends with a smoke test (`dist\python\python.exe -m bhop_gen --help`).
The result needs no Python installation: zip `launcher\dist` and ship it.

The launcher resolves `<appDir>\python\python.exe` + `<appDir>\bhop_gen` first; when run from a
development build inside the repository it falls back to `<repo>\.venv\Scripts\python.exe` with
the package taken from `<repo>\src`.
