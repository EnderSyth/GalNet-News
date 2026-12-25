<#
.SYNOPSIS
  Unpacks the game's text files (XML, XSD, Lua...) into reference\<version>\.
.DESCRIPTION
  Reads the base game and Egosoft DLC .cat/.dat archives directly; the game folder is never written to.
  A .cat line is "<path> <size> <mtime> <md5>", and the .dat holds the file contents in the same order.
  Later catalogs override earlier ones. Every extracted file is checked against its catalog MD5.
#>
[CmdletBinding()]
param(
    [string]$GamePath,
    [string]$OutputPath,
    [string[]]$Extension = @('.xml', '.xsd', '.xsl', '.dtd', '.lua', '.js', '.css', '.html', '.txt'),
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (-not $GamePath) { $GamePath = (Get-Content "$root\config.json" -Raw | ConvertFrom-Json).gamePath }
if (-not (Test-Path -LiteralPath "$GamePath\X4.exe")) { throw "X4.exe not found in '$GamePath'. Check config.json." }

$raw = (Get-Content -LiteralPath "$GamePath\version.dat" -Raw).Trim()
$version = '{0}.{1:00}' -f [math]::Floor([int]$raw / 100), ([int]$raw % 100)
if (-not $OutputPath) { $OutputPath = "$root\reference\$version" }
if ((Test-Path -LiteralPath $OutputPath) -and (Get-ChildItem -LiteralPath $OutputPath -Force | Select-Object -First 1)) {
    if (-not $Force) { throw "'$OutputPath' already has files. Use -Force to extract over them." }
}
$outRoot = [IO.Path]::GetFullPath($OutputPath).TrimEnd('\') + '\'
$line = [regex]'^(.+) (\d+) (\d+) ([0-9a-fA-F]{32})$'
$noHash = '0' * 32
$script:failed = 0

function Expand-Catalog([string]$Cat, [string]$Prefix) {
    $written = 0
    $stream = [IO.File]::OpenRead([IO.Path]::ChangeExtension($Cat, '.dat'))
    try {
        [long]$offset = 0
        foreach ($text in [IO.File]::ReadLines($Cat)) {
            $m = $line.Match($text)
            if (-not $m.Success) { throw "Unreadable line in ${Cat}: $text" }
            $name = $m.Groups[1].Value
            $size = [long]$m.Groups[2].Value
            $start = $offset
            $offset += $size
            if ([IO.Path]::GetExtension($name).ToLowerInvariant() -notin $Extension) { continue }

            $target = [IO.Path]::GetFullPath($outRoot + $Prefix + $name)
            if (-not $target.StartsWith($outRoot, [StringComparison]::OrdinalIgnoreCase)) { throw "Unsafe path in ${Cat}: $name" }
            $hash = $m.Groups[4].Value
            if ($size -eq 0 -and $hash -eq $noHash) {
                # Deletion marker used by differential catalogs
                if ([IO.File]::Exists($target)) { [IO.File]::Delete($target) }
                continue
            }
            $bytes = [byte[]]::new($size)
            $stream.Position = $start
            $stream.ReadExactly($bytes, 0, $size)
            if ($hash -ne $noHash -and [Convert]::ToHexString([Security.Cryptography.MD5]::HashData($bytes)) -ne $hash) {
                Write-Warning "MD5 mismatch: $name in $Cat"
                $script:failed++
            }
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
            [IO.File]::WriteAllBytes($target, $bytes)
            $written++
        }
    }
    finally { $stream.Dispose() }
    '{0,-45} {1,6} files' -f ($Prefix + [IO.Path]::GetFileName($Cat)), $written
}

"Extracting X4 $version to $outRoot"
Get-ChildItem -LiteralPath $GamePath -Filter '*.cat' -File | Where-Object Name -match '^\d+\.cat$' | Sort-Object Name |
    ForEach-Object { Expand-Catalog $_.FullName '' }
# Text pages also ship as loose files, which override the archives
if (Test-Path -LiteralPath "$GamePath\t") {
    [void][IO.Directory]::CreateDirectory($outRoot + 't')
    Copy-Item -Path "$GamePath\t\*.xml" -Destination ($outRoot + 't') -Force
}
foreach ($dlc in Get-ChildItem -LiteralPath "$GamePath\extensions" -Directory -Filter 'ego_dlc_*' | Sort-Object Name) {
    Get-ChildItem -LiteralPath $dlc.FullName -Filter '*.cat' -File | Where-Object Name -match '^(ext|subst)_.*(?<!_sig)\.cat$' | Sort-Object Name |
        ForEach-Object { Expand-Catalog $_.FullName "extensions\$($dlc.Name)\" }
    Copy-Item -LiteralPath "$($dlc.FullName)\content.xml" -Destination ($outRoot + "extensions\$($dlc.Name)\content.xml") -Force
}
if ($script:failed) { throw "$($script:failed) files failed their MD5 check." }
'Done. All files matched their catalog MD5.'
