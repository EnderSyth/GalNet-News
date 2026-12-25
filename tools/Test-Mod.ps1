<#
.SYNOPSIS
  Checks a mod's XML patches against the unpacked game files.
.DESCRIPTION
  For each <diff> file, loads the game file it targets, applies the DLC patches for that file, then applies
  the mod's operations in order. A selector that matches nothing is an error.
  Does not check Lua, MD/AI script logic, or conflicts with other installed mods.
.EXAMPLE
  ./tools/Test-Mod.ps1 galnet_bridge
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)][string]$Name,
    [string]$ModsPath,
    [string]$ReferencePath
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (-not $ModsPath) { $ModsPath = "$root\mods" }
$mod = Join-Path $ModsPath $Name
if (-not (Test-Path -LiteralPath "$mod\content.xml")) { throw "No content.xml in '$mod'." }
if (-not $ReferencePath) {
    $latest = Get-ChildItem -LiteralPath "$root\reference" -Directory | Where-Object Name -match '^\d+\.\d+$' |
        Sort-Object { [version]$_.Name } | Select-Object -Last 1
    if (-not $latest) { throw 'No unpacked game files. Run ./tools/Extract-Reference.ps1 first.' }
    $ReferencePath = $latest.FullName
}
$script:errors = 0
$script:warnings = 0
function Add-Problem([string]$Level, [string]$Text) {
    if ($Level -eq 'ERROR') { $script:errors++ } else { $script:warnings++ }
    "  ${Level}: $Text"
}
function Read-Xml([string]$Path) {
    $doc = [Xml.XmlDocument]::new()
    $doc.XmlResolver = $null
    $doc.Load($Path)
    , $doc
}

# Applies a <diff> to $Doc. Returns problem lines only when -Report is set.
function Invoke-Diff([Xml.XmlDocument]$Doc, [Xml.XmlDocument]$Diff, [switch]$Report) {
    foreach ($op in @($Diff.DocumentElement.ChildNodes | Where-Object NodeType -eq 'Element')) {
        $sel = $op.GetAttribute('sel')
        $label = "<$($op.LocalName) sel=`"$sel`">"
        if ($op.LocalName -notin 'add', 'replace', 'remove') { if ($Report) { Add-Problem ERROR "unknown operation $label" }; continue }
        try {
            $if = $op.GetAttribute('if')
            if ($if -and -not $Doc.CreateNavigator().Evaluate("boolean($if)")) { continue }
            $found = @($Doc.SelectNodes($sel))
        }
        catch { if ($Report) { Add-Problem ERROR "invalid XPath in $label" }; continue }
        if ($found.Count -eq 0) {
            if ($Report) {
                if ($op.GetAttribute('silent') -in 'true', '1') { Add-Problem WARNING "no match (marked silent) for $label" }
                else { Add-Problem ERROR "no match for $label" }
            }
            continue
        }
        if ($found.Count -gt 1 -and $Report) { Add-Problem WARNING "$($found.Count) matches for $label; a selector should match exactly one" }
        $node = $found[0]
        $new = @($op.ChildNodes | ForEach-Object { $Doc.ImportNode($_, $true) })
        $isAttribute = $node.NodeType -eq 'Attribute'
        switch ($op.LocalName) {
            'add' {
                $type = $op.GetAttribute('type')
                if ($isAttribute) { if ($Report) { Add-Problem ERROR "cannot add to an attribute: $label" } }
                elseif ($type.StartsWith('@')) { $node.SetAttribute($type.Substring(1), $op.InnerText) }
                else {
                    switch ($op.GetAttribute('pos')) {
                        'before' { foreach ($n in $new) { [void]$node.ParentNode.InsertBefore($n, $node) } }
                        'after' { $ref = $node; foreach ($n in $new) { $ref = $node.ParentNode.InsertAfter($n, $ref) } }
                        'prepend' { for ($i = $new.Count - 1; $i -ge 0; $i--) { [void]$node.PrependChild($new[$i]) } }
                        default { foreach ($n in $new) { [void]$node.AppendChild($n) } }
                    }
                }
            }
            'replace' {
                if ($isAttribute) { $node.Value = $op.InnerText }
                else {
                    foreach ($n in $new) { [void]$node.ParentNode.InsertBefore($n, $node) }
                    [void]$node.ParentNode.RemoveChild($node)
                }
            }
            'remove' {
                if ($isAttribute) { [void]$node.OwnerElement.RemoveAttributeNode($node) }
                else { [void]$node.ParentNode.RemoveChild($node) }
            }
        }
    }
}

"Checking $Name against $(Split-Path $ReferencePath -Leaf)"
$modRoot = (Resolve-Path -LiteralPath $mod).Path.TrimEnd('\') + '\'
$dlcs = @(Get-ChildItem -LiteralPath "$ReferencePath\extensions" -Directory -ErrorAction SilentlyContinue | Sort-Object Name)
$patches = 0

foreach ($file in Get-ChildItem -LiteralPath $mod -Recurse -File -Filter '*.xml') {
    $rel = $file.FullName.Substring($modRoot.Length)
    try { $xml = Read-Xml $file.FullName }
    catch { $rel; Add-Problem ERROR "not valid XML: $($_.Exception.InnerException.Message ?? $_.Exception.Message)"; continue }
    if ($rel -eq 'content.xml') {
        if ($xml.DocumentElement.GetAttribute('id') -ne $Name) { $rel; Add-Problem WARNING "id does not match the folder name '$Name'" }
        continue
    }
    if ($xml.DocumentElement.LocalName -ne 'diff') { continue }
    $patches++
    $rel
    $target = Join-Path $ReferencePath $rel
    if (-not (Test-Path -LiteralPath $target)) {
        $inDlc = @($dlcs | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName $rel) } | ForEach-Object { "extensions\$($_.Name)\$rel" })
        $hint = if ($inDlc) { "; it exists as $($inDlc -join ', '), so the patch needs that path" }
        Add-Problem ERROR "no such game file$hint"
        continue
    }
    $doc = Read-Xml $target
    if ($rel -notlike 'extensions\*') {
        foreach ($dlc in $dlcs) {
            $path = Join-Path $dlc.FullName $rel
            if (-not (Test-Path -LiteralPath $path)) { continue }
            $part = Read-Xml $path
            if ($part.DocumentElement.LocalName -eq 'diff') { Invoke-Diff $doc $part }
            elseif ($part.DocumentElement.LocalName -eq $doc.DocumentElement.LocalName) {
                foreach ($n in @($part.DocumentElement.ChildNodes)) { [void]$doc.DocumentElement.AppendChild($doc.ImportNode($n, $true)) }
            }
        }
    }
    Invoke-Diff $doc $xml -Report
}
"$patches patch files, $($script:errors) errors, $($script:warnings) warnings"
if ($script:errors) { exit 1 }
exit 0
