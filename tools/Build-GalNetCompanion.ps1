<#
.SYNOPSIS
  Freeze the Windows GalNet News companion and stage it beside the native bridge.
.DESCRIPTION
  Uses a private build environment and only the app's runtime assets. Requires
  x64 Python 3.11+ and PowerShell 7. Does not install anything in X4.
.PARAMETER EntryPoint
  Optional local test launcher that imports galnet as a package. Such builds
  cannot be packaged for release. Omit to build the standard companion.
#>
[CmdletBinding()]
param([string]$Python = 'python', [string]$EntryPoint)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path $PSScriptRoot -Parent
$app = Join-Path $root 'galnet'
$build = Join-Path $root 'build/galnet-companion'
$target = Join-Path $root 'mods/galnet_bridge/companion'
$entry = "$app/server.py"
$assetFolder = '.'
if ($EntryPoint) {
    $entry = (Get-Item -LiteralPath $EntryPoint -ErrorAction Stop).FullName
    if (-not $entry.EndsWith('.py') -or -not $entry.StartsWith("$root\tools\", [StringComparison]::OrdinalIgnoreCase)) {
        throw 'A local launcher must be a Python script under tools.'
    }
    # In package mode server.py and gamedata.py resolve assets beside galnet/*.py.
    $assetFolder = 'galnet'
}
$venv = Join-Path $build 'venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $venv)) {
    & $Python -m venv "$build/venv"
    if ($LASTEXITCODE) { throw 'Could not create the GalNet News build environment.' }
}
& $venv -c "import sys; assert sys.version_info >= (3,11) and sys.maxsize > 2**32, 'Requires x64 Python 3.11+'"
if ($LASTEXITCODE) { throw 'Check the build Python version.' }
& $venv -m pip install --disable-pip-version-check --only-binary=:all: 'pyinstaller==6.19.0'
if ($LASTEXITCODE) { throw 'Could not install PyInstaller.' }

$assets = foreach ($file in Get-ChildItem -LiteralPath $app -File) {
    if (($file.Extension -in '.html','.css','.mjs','.svg' -and $file.Name -notlike '*.test.mjs') -or
        $file.Name -in 'atlas.json','iconnames.json','gamedata.json') {
        '--add-data'
        "$($file.FullName);$assetFolder"
    }
}
$options = @('--noconfirm','--onedir','--windowed','--name','GalNet','--log-level','WARN',
    '--icon',"$root/design/logo/galnet.ico",'--workpath',"$build/work",'--specpath',$build,
    '--distpath',"$build/dist")
if ($EntryPoint) { $options += @('--paths', $root) }
# PyInstaller copies DLLs from the first program on PATH that has them. Offer it only Windows itself,
# so that the build does not depend on what else is installed. Its work folder remembers earlier choices.
if (Test-Path -LiteralPath "$build/work") { Remove-Item -LiteralPath "$build/work" -Recurse -Force }
$path = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    & $venv -m PyInstaller @options @assets $entry
} finally {
    $env:PATH = $path
}
if ($LASTEXITCODE -or -not (Test-Path -LiteralPath "$build/dist/GalNet/GalNet.exe")) {
    throw 'Could not build GalNet.exe.'
}

# Keep previous builds out of the mod, including obsolete runtime DLLs.
if (Test-Path -LiteralPath $target) {
    $prior = Join-Path $build ("previous-" + [guid]::NewGuid())
    if ((Resolve-Path -LiteralPath $target).Path -ne [IO.Path]::GetFullPath("$root/mods/galnet_bridge/companion") -or
        (Get-Item -LiteralPath $target).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected companion staging directory.'
    }
    Move-Item -LiteralPath $target -Destination $prior
    if (Test-Path -LiteralPath "$prior/manual-only.txt") {
        Copy-Item -LiteralPath "$prior/manual-only.txt" -Destination "$build/dist/GalNet/"
    }
}
Copy-Item -LiteralPath "$build/dist/GalNet" -Destination $target -Recurse
"Staged $target\GalNet.exe"
