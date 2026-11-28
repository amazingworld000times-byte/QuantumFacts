<#
.SYNOPSIS
    One-command Local -> GitHub -> GCP VM Auto-Update Script for QuantumFacts Studio.
    Commits local changes, pushes to GitHub, and immediately triggers GCP VM to pull & restart!
.EXAMPLE
    .\scripts\deploy_push.ps1 "Upgrade AI anchor and broadcast graphics"
#>
param(
    [string]$Message = "Update QuantumFacts Studio"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# Load .env values cleanly without exposing them in Git
$EnvMap = @{}
Get-Content ".env" | ForEach-Object {
    if ($_ -match '^\s*([^#][^=]*)=(.*)$') {
        $EnvMap[$matches[1].Trim()] = $matches[2].Trim()
    }
}

$Owner = $EnvMap["GITHUB_OWNER"]
$Repo = $EnvMap["GITHUB_REPO"]
$Branch = if ($EnvMap["GITHUB_BRANCH"]) { $EnvMap["GITHUB_BRANCH"] } else { "main" }
$Token = $EnvMap["GITHUB_TOKEN"]
$PublicUrl = $EnvMap["PUBLIC_BASE_URL"].TrimEnd("/")
$WebhookSecret = $EnvMap["DASHBOARD_WEBHOOK_SECRET"]

Write-Host "==> [1/3] Staging & committing local changes..." -ForegroundColor Cyan
git add -A
$status = git status --porcelain
if ($status) {
    git commit -m $Message
} else {
    Write-Host "    No new local changes to commit; pushing current HEAD." -ForegroundColor Yellow
}

Write-Host "==> [2/3] Pushing to GitHub ($Owner/$Repo@$Branch)..." -ForegroundColor Cyan
git -c credential.helper= push "https://${Owner}:${Token}@github.com/${Owner}/${Repo}.git" $Branch

Write-Host "==> [3/3] Triggering automatic git pull & restart on GCP VM ($PublicUrl)..." -ForegroundColor Cyan
try {
    $resp = Invoke-RestMethod -Method Post -Uri "$PublicUrl/api/webhooks/deploy-pull" -Headers @{ "X-Webhook-Secret" = $WebhookSecret } -TimeoutSec 60
    Write-Host "    GCP VM UPDATED & RESTARTING!" -ForegroundColor Green
    if ($resp.output) { Write-Host $resp.output -ForegroundColor Gray }
} catch {
    Write-Host "    Auto-webhook returned: $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "    (Tip: On first upgrade before /api/webhooks/deploy-pull exists on VM, click 'Update from GitHub' once in Tab 5 of $PublicUrl!)" -ForegroundColor Yellow
}
