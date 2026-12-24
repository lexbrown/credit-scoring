$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$context = & kubectl config current-context
if ($LASTEXITCODE -ne 0) { throw 'Cannot read Kubernetes context' }
if ($context.Trim() -ne 'kind-mlops-hw2') {
    throw 'Select kind-mlops-hw2 first. This manifest is adjusted for the local kind cluster.'
}
$nodeJson = & kubectl get nodes -o json
if ($LASTEXITCODE -ne 0) { throw 'Cannot read cluster nodes' }
$nodes = $nodeJson | ConvertFrom-Json
if (@($nodes.items).Count -ne 1) { throw 'This setup expects the single-node homework kind cluster' }
$node = $nodes.items[0]
$nodeName = $node.metadata.name
$address = $node.status.addresses | Where-Object { $_.type -eq 'InternalIP' } | Select-Object -First 1
$nodeHostnameAddress = $node.status.addresses | Where-Object { $_.type -eq 'Hostname' } | Select-Object -First 1
if (-not $address -or -not $nodeHostnameAddress) { throw 'Node InternalIP or Hostname is missing' }

# Trust the public serving certificate read directly from our local kind node.
# No private key is read and TLS certificate verification remains enabled.
$certificateLines = & docker exec $nodeName cat /var/lib/kubelet/pki/kubelet.crt
if ($LASTEXITCODE -ne 0) { throw 'Cannot read the public kubelet certificate from the kind node' }
$certificateText = ($certificateLines -join "`n") + "`n"
$match = [regex]::Match($certificateText, '(?s)-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----')
if (-not $match.Success) { throw 'The node did not return a PEM certificate' }
$der = [Convert]::FromBase64String(($match.Groups[1].Value -replace '\s', ''))
$publicCertificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($der)
$certificateDns = $publicCertificate.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::DnsName, $false)
if ($certificateDns -ne $nodeHostnameAddress.address) {
    throw "The kubelet certificate DNS name differs from the node Hostname: $certificateDns"
}
$configMap = @{
    apiVersion = 'v1'
    kind = 'ConfigMap'
    metadata = @{ name = 'metrics-server-kubelet-ca'; namespace = 'kube-system' }
    data = @{ 'ca.crt' = $certificateText }
}
$configMap | ConvertTo-Json -Depth 10 | & kubectl apply -f -
if ($LASTEXITCODE -ne 0) { throw 'Cannot configure the trusted kubelet certificate' }

& kubectl apply -f (Join-Path $PSScriptRoot 'infra/metrics-server-kind.yaml')
if ($LASTEXITCODE -ne 0) { throw 'Metrics Server apply failed' }

# Resolve the certificate's hostname to the real node address inside the Pod.
$patch = @{ spec = @{ template = @{ spec = @{ hostAliases = @(@{ ip = $address.address; hostnames = @($nodeHostnameAddress.address) }) } } } }
$patchPath = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString() + '.json')
try {
    [System.IO.File]::WriteAllText($patchPath, ($patch | ConvertTo-Json -Depth 10), [System.Text.UTF8Encoding]::new($false))
    & kubectl -n kube-system patch deployment metrics-server --type=merge --patch-file $patchPath
    if ($LASTEXITCODE -ne 0) { throw 'Cannot configure node hostname resolution' }
} finally {
    Remove-Item -ErrorAction SilentlyContinue $patchPath
}
& kubectl -n kube-system rollout restart deployment/metrics-server
if ($LASTEXITCODE -ne 0) { throw 'Cannot restart Metrics Server after certificate configuration' }
& kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s
if ($LASTEXITCODE -ne 0) { throw 'Metrics Server did not become ready' }
& kubectl wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=180s
if ($LASTEXITCODE -ne 0) { throw 'Metrics API did not become available' }
Write-Host 'Metrics Server is ready. Check: kubectl top nodes'
