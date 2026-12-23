<#
.SYNOPSIS
Runs the release gate without anybody at the PC: all test claims, three times, with the model.

.DESCRIPTION
First the two short evals: 13 documents and photos to read, 30 assessments to review. Then about 85
claims a pass, 10 to 60 seconds each, so three passes take one to four hours: a job for the night.
Everything is written to evals/runs/ (not in git). A run that stops half-way goes on where it was
when you start the script again.

Needs Ollama and the app's containers ("docker compose up -d"). Do not use the app during the run:
the model answers one question at a time.

The documents are measured only when nothing is missing: the photos (data/samples/get_photos.py)
and the image of the scan reader, about 5 GB ("docker compose --profile scans pull docling").
Without them the script says "NOT MEASURED, documents" and does the rest.

.EXAMPLE
.\evals\night-run.ps1            # now
.\evals\night-run.ps1 -Runs 1    # one pass only, for a quick look
#>
param([int]$Runs = 3)

Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not $env:LLM_PROVIDER) { $env:LLM_PROVIDER = "ollama" }  # what the app uses
New-Item -ItemType Directory -Force evals/runs | Out-Null
$log = "evals/runs/night-$(Get-Date -Format 'yyyy-MM-dd-HHmm').log"

# Fail now, with a clear reason, and not once per claim.
foreach ($service in @{ Name = "Ollama"; Url = "http://localhost:11434/api/version" },
                     @{ Name = "Keycloak"; Url = "http://localhost:8081/auth/realms/claims" },
                     @{ Name = "The policy service"; Url = "http://localhost:5080/health/live" }) {
    try { Invoke-WebRequest $service.Url -UseBasicParsing -TimeoutSec 10 | Out-Null }
    catch {
        "$($service.Name) does not answer at $($service.Url). Nothing was run." | Tee-Object $log
        exit 2
    }
}

# The app's scan reader cannot be reached from the PC, on purpose (see compose.yaml), so the gate
# starts one of its own for the sample scans. It never downloads the image.
$reader = "claims-gate-docling"
$started = $false
if (-not $env:DOCLING_URL) {
    $image = (docker compose --profile scans config --format json | ConvertFrom-Json).services.docling.image
    if ($image -and (docker image ls -q $image)) {
        docker run -d --rm --name $reader -p 127.0.0.1:5001:5001 -e HF_HUB_OFFLINE=1 $image | Out-Null
        $started = $LASTEXITCODE -eq 0
    }
}
try {
    if ($started) {
        $env:DOCLING_URL = "http://localhost:5001"
        foreach ($attempt in 1..60) {  # it needs up to a minute to start
            try { Invoke-WebRequest "$env:DOCLING_URL/health" -UseBasicParsing -TimeoutSec 5 | Out-Null; break }
            catch { Start-Sleep 3 }
        }
    }
    uv run python -m claims_worker.evals_gate run --runs $Runs 2>&1 | Tee-Object $log
    $result = $LASTEXITCODE
}
finally {  # also after Ctrl+C
    if ($started) {
        docker stop $reader | Out-Null
        Remove-Item Env:DOCLING_URL  # a second start in this window needs a new reader
    }
}
if ($result -eq 0) { "Passed. Commit evals/gate-result.json." } else { "Not passed. See $log." }
exit $result
