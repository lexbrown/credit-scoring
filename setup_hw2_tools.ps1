# Download official Windows x64 binaries into the current user's local tools.
# No machine-wide PATH changes or administrator rights are needed.
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$toolsDirectory = Join-Path $env:LOCALAPPDATA 'hse-mlops-tools'
New-Item -ItemType Directory -Force -Path $toolsDirectory | Out-Null

function Install-VerifiedBinary {
    param([string]$Name, [string]$DownloadUrl, [string]$ChecksumUrl)
    $target = Join-Path $toolsDirectory $Name
    $checksumPath = Join-Path $toolsDirectory "$Name.sha256"
    Invoke-WebRequest -UseBasicParsing -Uri $ChecksumUrl -OutFile $checksumPath
    $checksumText = Get-Content -Raw -Path $checksumPath
    $expectedHash = ($checksumText.Trim() -split '\s+')[0].ToLowerInvariant()
    if ($expectedHash -notmatch '^[0-9a-f]{64}$') {
        throw "Unexpected checksum response for $Name"
    }
    if (Test-Path $target) {
        $actualHash = (Get-FileHash -Algorithm SHA256 $target).Hash.ToLowerInvariant()
        if ($actualHash -eq $expectedHash) {
            Write-Host "$Name already exists and its checksum matches."
            return
        }
    }
    $temporary = "$target.download"
    Write-Host "Downloading $Name..."
    Invoke-WebRequest -UseBasicParsing -Uri $DownloadUrl -OutFile $temporary
    $actualHash = (Get-FileHash -Algorithm SHA256 $temporary).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) {
        Remove-Item $temporary
        throw "Checksum mismatch for $Name"
    }
    Move-Item -Force $temporary $target
}

Install-VerifiedBinary -Name 'kind.exe' -DownloadUrl 'https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-windows-amd64' -ChecksumUrl 'https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-windows-amd64.sha256sum'
Install-VerifiedBinary -Name 'kubectl.exe' -DownloadUrl 'https://dl.k8s.io/release/v1.35.8/bin/windows/amd64/kubectl.exe' -ChecksumUrl 'https://dl.k8s.io/release/v1.35.8/bin/windows/amd64/kubectl.exe.sha256'

Write-Host "Tools installed in $toolsDirectory"
& (Join-Path $toolsDirectory 'kind.exe') version
if ($LASTEXITCODE -ne 0) { throw 'kind.exe did not start' }
& (Join-Path $toolsDirectory 'kubectl.exe') version --client
if ($LASTEXITCODE -ne 0) { throw 'kubectl.exe did not start' }
Write-Host 'In the parent PowerShell run: $env:Path = "$env:LOCALAPPDATA\hse-mlops-tools;$env:Path"'
