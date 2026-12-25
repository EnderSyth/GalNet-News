<#
.SYNOPSIS
  Copies one mod from mods\ into the game's extensions folder.
.DESCRIPTION
  Validates first, and backs up any installed copy to backups\ before replacing it.
  Only extensions\<Name> is touched. Use -WhatIf to preview.
  Stops if X4 or a program inside the installed mod is running. Keeps the GalNet News companion's manual-only.txt.
.EXAMPLE
  ./tools/Deploy-Mod.ps1 galnet_bridge -WhatIf
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory, Position = 0)][ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Name,
    [string]$GamePath,
    [switch]$SkipValidation
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (-not $GamePath) { $GamePath = (Get-Content "$root\config.json" -Raw | ConvertFrom-Json).gamePath }
$source = "$root\mods\$Name"
$target = "$GamePath\extensions\$Name"
if ($Name -like 'ego_dlc_*') { throw 'Refusing to replace an Egosoft DLC.' }
if (-not (Test-Path -LiteralPath "$source\content.xml")) { throw "No mod at '$source'." }
if (-not (Test-Path -LiteralPath "$GamePath\extensions")) { throw "No extensions folder in '$GamePath'. Check config.json." }
if (-not $WhatIfPreference -and (Get-Process -Name X4 -ErrorAction SilentlyContinue)) { throw 'X4 is running. Close it first.' }
# Windows locks the files of a running program, which would leave the installed mod half deleted.
if (-not $WhatIfPreference -and (Test-Path -LiteralPath $target)) {
    $inside = (Resolve-Path -LiteralPath $target).ProviderPath + '\'
    $running = Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($inside, [StringComparison]::OrdinalIgnoreCase) }
    if ($running) {
        throw "The installed mod is in use by $(($running | ForEach-Object { "$($_.Name) (PID $($_.Id))" }) -join ', '). Close it first. Nothing was deployed."
    }
}

if (-not $SkipValidation) {
    & "$PSScriptRoot\Test-Mod.ps1" $Name
    if ($LASTEXITCODE) { throw 'Validation failed; nothing was deployed.' }
}
if ($PSCmdlet.ShouldProcess($target, "Deploy $Name")) {
    # The player's choice to start the companion by hand.
    $manual = Test-Path -LiteralPath "$target\companion\manual-only.txt"
    if (Test-Path -LiteralPath $target) {
        $backup = "$root\backups\$Name-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        [void](New-Item -ItemType Directory -Force -Path "$root\backups")
        Copy-Item -LiteralPath $target -Destination $backup -Recurse
        "Backed up the installed copy to $backup"
        Remove-Item -LiteralPath $target -Recurse -Force -Confirm:$false
    }
    Copy-Item -LiteralPath $source -Destination $target -Recurse
    if ($manual -and (Test-Path -LiteralPath "$target\companion")) {
        [void](New-Item -ItemType File -Force -Path "$target\companion\manual-only.txt")
    }
    "Deployed to $target"
}
