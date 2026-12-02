# Shares the Setu test build running on THIS computer through a temporary public link
# (Cloudflare quick tunnel, https://<random>.trycloudflare.com). Nothing is changed on Render or Vercel.
#
# For demos with TEST DATA ONLY. Anyone who has the link can reach the sign-in page while this runs.
# Do not enter real donor PAN/Aadhaar numbers or real documents. Close the windows to stop sharing.
#
# Usage: double-click share-setu.cmd, or: powershell -ExecutionPolicy Bypass -File ".\share-setu.ps1"
$ErrorActionPreference = "Stop"
$target = "E:\setu-local"
$repo = "https://github.com/nagarajnattonai-commits/NGO_compilance_system.git"
$branch = "main"

foreach ($tool in "git", "python", "npm.cmd") {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not installed or not on PATH" }
}
if (-not (Get-Command "cloudflared" -ErrorAction SilentlyContinue)) {
    Write-Host "cloudflared is not installed. Install it once with:" -ForegroundColor Yellow
    Write-Host "  winget install --id Cloudflare.cloudflared" -ForegroundColor Yellow
    Write-Host "then close this window and run share-setu again."
    exit 1
}

# Stop anything this script started last time.
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

if (-not (Test-Path "$target\.git")) {
    Write-Host "Cloning $branch into $target ..."
    git clone --branch $branch $repo $target
} else {
    Write-Host "Updating $target ..."
    git -C $target fetch origin $branch
    git -C $target checkout $branch
    git -C $target pull --ff-only origin $branch
}

Write-Host "Installing API dependencies ..."
Set-Location "$target\apps\api"
if (-not (Test-Path ".venv")) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
.\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt

Write-Host "Creating the test organization and test accounts ..."
$accounts = "$target\dev-test-accounts.txt"
$env:APP_ENV = "development"
.\.venv\Scripts\python.exe -m app.seed_test_accounts --output $accounts

Write-Host "Opening the public tunnel ..."
$tunnelLog = "$target\tunnel.log"
Remove-Item $tunnelLog -ErrorAction SilentlyContinue
Start-Process cloudflared -ArgumentList "tunnel", "--no-autoupdate", "--url", "http://localhost:3000", "--logfile", $tunnelLog -WindowStyle Minimized
$publicUrl = $null
for ($i = 0; $i -lt 40 -and -not $publicUrl; $i++) {
    Start-Sleep -Seconds 2
    if (Test-Path $tunnelLog) {
        $match = Select-String -Path $tunnelLog -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($match) { $publicUrl = $match.Matches[0].Value }
    }
}
if (-not $publicUrl) { throw "The tunnel did not start. See $tunnelLog" }

# A fresh random key shared only by this computer's API and website (never the public development default).
$bytes = New-Object byte[] 48
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$proxyKey = [Convert]::ToBase64String($bytes)

$outbox = "$target\dev-outbox"
New-Item -ItemType Directory -Force -Path $outbox | Out-Null

# API: listens on this computer only (127.0.0.1); only the website is reachable through the tunnel.
$apiCommand = "Set-Location '$target\apps\api'; `$env:APP_ENV='development'; `$env:APP_ORIGIN='$publicUrl'; `$env:BRAND_PROXY_KEY='$proxyKey'; `$env:DEV_EMAIL_OUTBOX_DIR='$outbox'; `$env:PLATFORM_ADMIN_EMAILS='operator@setu.test'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $apiCommand

Write-Host "Building the website (takes a minute or two) ..."
Set-Location "$target\apps\web"
npm.cmd install --no-audit --no-fund
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw "The website build failed" }
# A production build: the development server refuses pages opened from another address.
$webCommand = "Set-Location '$target\apps\web'; `$env:APP_ORIGIN='$publicUrl'; `$env:BRAND_PROXY_KEY='$proxyKey'; npm.cmd run start -- --hostname 127.0.0.1 --port 3000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $webCommand

Write-Host "Waiting for the website ..."
for ($i = 0; $i -lt 60; $i++) {
    try { Invoke-WebRequest "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 3 | Out-Null; break } catch { Start-Sleep -Seconds 3 }
}

Set-Clipboard -Value $publicUrl
Write-Host ""
Write-Host "Setu is shared at: $publicUrl   (copied to the clipboard)" -ForegroundColor Green
Write-Host "Test sign-ins are in $accounts - give testers only the accounts they need."
Write-Host "Sign-up and password-reset emails are saved in $outbox (not sent)."
Write-Host "TEST DATA ONLY. The link changes every time you run this script."
Write-Host "To stop sharing: close the two Setu PowerShell windows and run:  Stop-Process -Name cloudflared"
Start-Process $publicUrl
Start-Process notepad.exe $accounts
