param(
    [Parameter(Mandatory=$true)][string[]]$Artifact,
    [Parameter(Mandatory=$true)][string]$CertificateThumbprint,
    [string]$SignTool = 'signtool.exe',
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
$cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$CertificateThumbprint"
if (-not $cert.HasPrivateKey) { throw 'The selected certificate has no accessible private key.' }
if ($cert.Subject -eq $cert.Issuer) { throw 'Public releases require a publicly trusted signing certificate.' }
if ($cert.NotAfter -le (Get-Date)) { throw 'The signing certificate has expired.' }
foreach ($item in $Artifact) {
    $resolved = (Resolve-Path -LiteralPath $item).Path
    & $SignTool sign /sha1 $CertificateThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $resolved
    if ($LASTEXITCODE -ne 0) { throw "Signing failed for $resolved" }
    $signature = Get-AuthenticodeSignature -LiteralPath $resolved
    if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate) {
        throw "Signature or timestamp verification failed for $resolved"
    }
}
