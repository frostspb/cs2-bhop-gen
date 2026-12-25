param(
    [switch]$SelfContained,
    [string]$PythonVersion = "3.12.10",
    [string]$PythonSha256 = "4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3",  # MD5 fe8ef205f2e9c3ba44d0cf9954e1abd3 per python.org
    [string]$Configuration = "Release"
)

# Builds the standalone launcher distribution in launcher\dist\:
#   BhopLauncher.exe (+ WPF app files)
#   python\   Windows Embeddable Package (python.exe, python3XX._pth, stdlib zip)
#   bhop_gen\ the generator package copied from src\bhop_gen
# The embeddable package ignores PYTHONPATH: python3XX._pth lists the import roots.

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepoRoot = Split-Path -Parent $PSScriptRoot
$LauncherDir = Join-Path $RepoRoot "launcher"
$DistDir = Join-Path $LauncherDir "dist"
$CacheDir = Join-Path $env:LOCALAPPDATA "bhop-gen\cache"
$PackageSrc = Join-Path $RepoRoot "src\bhop_gen"
$PackageDest = Join-Path $DistDir "bhop_gen"

$ArchiveName = "python-$PythonVersion-embed-amd64.zip"
$ArchiveUrl = "https://www.python.org/ftp/python/$PythonVersion/$ArchiveName"
$ArchivePath = Join-Path $CacheDir $ArchiveName

function Assert-Hash {
    param([string]$Path, [string]$Expected)
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
    if ($actual -ne $Expected) {
        throw "SHA256 mismatch for $Path (expected $Expected, got $actual)"
    }
}

# 1. Embeddable Python (download once, verify the pinned hash, keep in the cache).
New-Item -ItemType Directory -Path $CacheDir -Force | Out-Null
if (-not (Test-Path -LiteralPath $ArchivePath)) {
    Write-Host "Downloading $ArchiveUrl"
    Invoke-WebRequest -Uri $ArchiveUrl -OutFile $ArchivePath -UseBasicParsing
}
Assert-Hash -Path $ArchivePath -Expected $PythonSha256

# 2. Publish the launcher.
$PublishArgs = @(
    "publish", (Join-Path $LauncherDir "src\BhopLauncher\BhopLauncher.csproj"),
    "-c", $Configuration, "-r", "win-x64",
    "-p:PublishDir=$DistDir\", "--nologo", "-v", "q"
)
if ($SelfContained) {
    $PublishArgs += @("--self-contained", "-p:PublishSingleFile=true", "-p:IncludeNativeLibrariesForSelfExtract=true")
} else {
    $PublishArgs += "--self-contained", "false"
}
& dotnet @PublishArgs
if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed with exit code $LASTEXITCODE" }

# 3. Python runtime + generator package.
Remove-Item -LiteralPath (Join-Path $DistDir "python") -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PackageDest -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path (Join-Path $DistDir "python") -Force | Out-Null
Expand-Archive -LiteralPath $ArchivePath -DestinationPath (Join-Path $DistDir "python") -Force

$PthFile = Get-ChildItem -LiteralPath (Join-Path $DistDir "python") -Filter "python*._pth" | Select-Object -First 1
if (-not $PthFile) { throw "python*._pth not found in the embeddable package" }
# Import roots: the runtime dir itself and the sibling package folder (dist\bhop_gen).
$PthLines = @(Get-Content -LiteralPath $PthFile.FullName | ForEach-Object {
    if ($_ -match '^\s*#import site') { ".." }  # add the package root, keep the comment
    $_
})
Set-Content -LiteralPath $PthFile.FullName -Value $PthLines -Encoding ascii
Write-Host "Wrote $($PthFile.Name): $($PthLines -join ' | ')"

robocopy $PackageSrc $PackageDest /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with exit code $LASTEXITCODE" }
$global:LASTEXITCODE = 0

# 4. Smoke test: the embedded interpreter must import bhop_gen from the dist folder.
$EmbeddedPython = Join-Path $DistDir "python\python.exe"
& $EmbeddedPython -m bhop_gen --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "embedded python cannot run bhop_gen (exit code $LASTEXITCODE)" }
Write-Host "Packaged -> $DistDir"
