<#
Lets only your Windows account, administrators and Windows itself open
backups/ and integrations/. Run it once, as the account you use RHYFTWALKER
with; files added later get the same protection. Why: docs/operations.md
#>
param(
    [string[]]$Folder = @("backups", "integrations" | ForEach-Object { Join-Path (Split-Path $PSScriptRoot) $_ })
)
$ErrorActionPreference = "Stop"
$me = [Security.Principal.WindowsIdentity]::GetCurrent()
# By SID, because the names differ between languages: you, SYSTEM, Administrators.
$allowed = @($me.User.Value, "S-1-5-18", "S-1-5-32-544")

function Invoke-Icacls {
    $output = & icacls.exe @args
    if ($LASTEXITCODE -ne 0) { throw "icacls $($args -join ' ') failed: $output" }
}

function Get-Allowed([string]$Path) {
    (Get-Acl -LiteralPath $Path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
        ForEach-Object { $_.IdentityReference.Value } | Select-Object -Unique
}

foreach ($path in $Folder) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { throw "$path does not exist." }
    $path = (Resolve-Path -LiteralPath $path).ProviderPath
    # Nothing from the parent folder, these three, and nobody else.
    $grants = $allowed | ForEach-Object { "*${_}:(OI)(CI)F" }
    Invoke-Icacls $path /inheritance:r /grant:r @grants /Q
    foreach ($sid in @(Get-Allowed $path | Where-Object { $_ -notin $allowed })) {
        Invoke-Icacls $path /remove "*$sid" /Q
    }
    # Everything inside goes by the folder.
    $inside = @(Get-ChildItem -LiteralPath $path -Recurse -Force)
    if ($inside) { Invoke-Icacls (Join-Path $path "*") /reset /T /Q }

    # Prove it, instead of trusting that the commands did what was meant.
    foreach ($item in @(Get-Item -LiteralPath $path -Force) + $inside) {
        foreach ($sid in Get-Allowed $item.FullName) {
            if ($sid -notin $allowed) { throw "$($item.FullName) can still be opened by $sid." }
        }
    }
    Write-Output "$path is limited to $($me.Name), administrators and Windows."
}
