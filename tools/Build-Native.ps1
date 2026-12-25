<#
.SYNOPSIS
  Builds X4Native and this repo's C++ mods.
.DESCRIPTION
  Fetches X4Native at a pinned commit into external\X4Native (not in git), builds it, then builds native\*.
  Mod DLLs go to mods\<id>\native\. Nothing is copied to the game: use Deploy-Mod.ps1 or -InstallX4Native.
  The C++ runtime is linked into every DLL. Steam installs the 2019 runtime with X4, and std::mutex in
  X4Native crashes on a runtime that is older than the compiler.
.PARAMETER InstallX4Native
  Also installs X4Native into the game's extensions\x4native folder.
#>
[CmdletBinding()]
param([switch]$InstallX4Native)
$ErrorActionPreference = 'Stop'
# Update for game build 900-634655
$commit = '6819c485a2e23c1c2bb959371002c1cd5651e29e'
$root = Split-Path $PSScriptRoot -Parent
$gamePath = (Get-Content "$root\config.json" -Raw | ConvertFrom-Json).gamePath
$x4n = "$root\external\X4Native"

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'Visual Studio C++ build tools not found.' }
$cmake = "$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"

function Invoke-Tool([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments | Out-Host
    if ($LASTEXITCODE) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

if (-not (Test-Path "$x4n\.git")) { Invoke-Tool git @('clone', '--quiet', 'https://github.com/eg3r/X4Native.git', $x4n) }
if ((git -C $x4n rev-parse HEAD) -ne $commit) {
    Invoke-Tool git @('-C', $x4n, 'fetch', '--quiet', 'origin')
    Invoke-Tool git @('-C', $x4n, 'checkout', '--quiet', $commit)
}
$cache = "$x4n\build\CMakeCache.txt"
if (-not (Test-Path $cache) -or -not (Select-String -LiteralPath $cache -Pattern '^CMAKE_MSVC_RUNTIME_LIBRARY.*=MultiThreaded$' -Quiet)) {
    Invoke-Tool $cmake @('-S', $x4n, '-B', "$x4n\build", '-A', 'x64', '-Wno-dev', '-DINSTALL_SDK=OFF',
        '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded', "-DX4_GAME_DIR=$($gamePath -replace '\\', '/')")
}
Invoke-Tool $cmake @('--build', "$x4n\build", '--config', 'Release', '--parallel', '--', '/v:minimal', '/nologo')

foreach ($project in Get-ChildItem "$root\native" -Directory) {
    $build = "$root\build\$($project.Name)"
    if (-not (Test-Path "$build\CMakeCache.txt")) { Invoke-Tool $cmake @('-S', $project.FullName, '-B', $build, '-A', 'x64') }
    Invoke-Tool $cmake @('--build', $build, '--config', 'Release', '--', '/v:minimal', '/nologo')
}

if ($InstallX4Native) {
    if (Get-Process -Name X4 -ErrorAction SilentlyContinue) { throw 'X4 is running. Close it first.' }
    Invoke-Tool $cmake @('--install', "$x4n\build", '--prefix', "$gamePath\extensions\x4native", '--config', 'Release')
}
