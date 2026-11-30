#Requires -Version 5.1
<#
.SYNOPSIS
    Authenticode-sign Windows PE/MSI files for an OpenFOAM GUI release.

.DESCRIPTION
    Signs the given files with SHA-256 Authenticode and an RFC-3161 timestamp.

    The certificate comes from two repository secrets (set both or neither):

        WINDOWS_CERT_PFX_BASE64  base64-encoded PFX (PKCS#12) certificate
        WINDOWS_CERT_PASSWORD    password for that PFX

    When either secret is missing the script prints a loud warning and exits 0,
    so CI still produces artifacts — but they are UNSIGNED (the situation that
    triggers "Windows protected your PC" SmartScreen warnings). This is by
    design: the repo must never hardcode or fabricate a certificate.

    See packaging/SIGNING.md for how to obtain a trusted certificate
    (traditional CA, Azure Artifact Signing, or the free SignPath Foundation
    program for open-source projects).

.EXAMPLE
    ./packaging/sign-pe.ps1 -Paths dist/openfoam-gui/openfoam-gui.exe
    ./packaging/sign-pe.ps1 -Paths dist/OpenFOAM-GUI-1.1.0-windows-x64.msi
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Paths,

    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)

$ErrorActionPreference = 'Stop'

$certB64 = $env:WINDOWS_CERT_PFX_BASE64
$certPassword = $env:WINDOWS_CERT_PASSWORD

if (-not $certB64 -or -not $certPassword) {
    Write-Host '::warning::WINDOWS_CERT_PFX_BASE64 / WINDOWS_CERT_PASSWORD not set - shipping artifacts UNSIGNED. Users will see SmartScreen warnings. See packaging/SIGNING.md to fix.'
    exit 0
}

$sdkRoot = 'C:\Program Files (x86)\Windows Kits\10\bin'
$signtool = Get-ChildItem $sdkRoot -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\x64\\' } |
    Sort-Object -Property FullName -Descending |
    Select-Object -First 1

if (-not $signtool) {
    Write-Host '::error::signtool.exe not found under $sdkRoot - is the Windows SDK installed?'
    exit 1
}

$tempDir = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$certPath = Join-Path $tempDir ('codesign-' + [Guid]::NewGuid().ToString('N') + '.pfx')

try {
    [IO.File]::WriteAllBytes($certPath, [Convert]::FromBase64String($certB64))

    foreach ($item in $Paths) {
        $file = (Resolve-Path $item).Path
        Write-Host "=== signtool sign $file"
        & $signtool.FullName sign /fd SHA256 /f $certPath /p $certPassword /tr $TimestampUrl /td SHA256 /v $file
        if ($LASTEXITCODE -ne 0) {
            Write-Host "::error::signtool failed for $file (exit $LASTEXITCODE)"
            exit $LASTEXITCODE
        }
        & $signtool.FullName verify /pa /v $file | Write-Host
    }

    Write-Host 'Authenticode signing complete.'
}
finally {
    Remove-Item $certPath -Force -ErrorAction SilentlyContinue
}
