<#
  One command to bring this PC up to date and publish to the DEMO Worker.
  ParaIQ only. It stops at the first problem and never touches the live Worker.

      powershell -ExecutionPolicy Bypass -File C:\paraplanner-demo\publish-demo.ps1
      powershell -ExecutionPolicy Bypass -File C:\paraplanner-demo\publish-demo.ps1 -Build    also preflight and build the installer

  Merge the pull requests on GitHub first. Close the app and VS Code before running.
#>
param([switch]$Build)
$ErrorActionPreference = 'Stop'

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
# Run a program and stop if it says it failed.
function Run([string]$what, [scriptblock]$do) {
  & $do
  if ($LASTEXITCODE) { throw "Stopped: $what failed. Send me the red lines above." }
}

# Bring one folder to the merged main. Local edits are set aside with git stash, never thrown away.
function Update-Repo([string]$repo) {
  if (-not (Test-Path "$repo\.git")) { throw "Stopped: the folder $repo is missing or is not a git copy." }
  if (git -C $repo status --porcelain) {
    Run "setting aside local changes in $repo" { git -C $repo stash push -q -u -m "set-aside-$(Get-Date -Format yyyyMMdd-HHmmss)" }
    Write-Host "Local changes in $repo were set aside (git -C $repo stash list)." -ForegroundColor Yellow
  }
  Run "checkout in $repo" { git -C $repo checkout -q main }
  Run "update of $repo" { git -C $repo pull -q --ff-only origin main }
  # An earlier checkout may have turned line endings into Windows ones. Write those files again.
  if (git -C $repo ls-files --eol | Select-String '^i/lf\s+w/crlf') {
    Run "rewriting the files in $repo" { git -C $repo rm -r -q --cached . ; git -C $repo reset -q --hard }
  }
}

$app = "C:\paraplanner-demo"
$kb  = "C:\paraplanner-knowledgebase"
$res = "$app\backend\app\res_local"
# Holds the compliance master the version check compares with.
$master = "C:\adviseriq-knowledgebase"

Step "Backing up the kits"
$backup = "C:\_archive\paraiq-kits-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory -Force $backup | Out-Null
Copy-Item "$res\*" $backup -Recurse -Force
Write-Host $backup

Step "Updating the folders"
# The kit folders are copies made by this script, so they are reset before the update.
Run "resetting the kit copies" { git -C $app checkout -q -- backend/app/res_local }
foreach ($repo in $kb, $master, $app) { Update-Repo $repo }

Step "Copying the kits"
foreach ($k in "comprehension","readiness","soa","roa") {
  New-Item -ItemType Directory -Force "$res\$k" | Out-Null
  Copy-Item "$kb\kits\$k\*" "$res\$k\" -Force
}
Run "version check" { python "$app\version_check.py" --kb $kb --master $master }

Step "Checking the demo address"
$file = "$HOME\ParaIQ-targets.json"
if (-not (Test-Path $file)) { throw "Stopped: $file is missing." }
$t = Get-Content $file -Raw | ConvertFrom-Json
if (-not $t.demo.url -or -not $t.demo.secret) { throw "Stopped: $file has no demo address and secret." }
if ($t.live.url -and $t.demo.url.TrimEnd('/') -eq $t.live.url.TrimEnd('/')) { throw "Stopped: demo and live are the same address." }
Write-Host "Demo Worker: $($t.demo.url)"
$want = [regex]::Match((Get-Content "$app\kit-service\worker.js" -Raw -Encoding UTF8), 'const WORKER_BUILD = "([^"]+)"').Groups[1].Value
if (-not $want) { throw "Stopped: the Worker build number could not be read." }

function Status {
  Invoke-RestMethod "$($t.demo.url.TrimEnd('/'))/admin/status" -Headers @{ "X-Admin-Secret" = $t.demo.secret; "User-Agent" = "paraiq-promote/1.0" }
}
$s = Status
if ($s.channel -ne 'demo') { throw "Stopped: that Worker says its channel is '$($s.channel)', not 'demo'. Nothing was changed." }

if ($s.worker_build -ne $want) {
  Step "Updating the demo Worker (the one step that is by hand)"
  Get-Content "$app\kit-service\worker.js" -Raw -Encoding UTF8 | Set-Clipboard
  Write-Host "The new worker.js is on your clipboard."
  Write-Host "In Cloudflare open the Worker at $($t.demo.url), choose Edit code, select all, paste, Deploy, promote to 100%."
  Read-Host "Press Enter when it is deployed"
  $s = Status
  if ($s.worker_build -ne $want) { throw "Stopped: the Worker reports build '$($s.worker_build)', expected '$want'." }
  if ($s.channel -ne 'demo') { throw "Stopped: the channel is now '$($s.channel)'." }
}
Write-Host "Worker build $want, channel demo."

Step "Dry run"
Run "kit dry run" { python "$app\kit-service\publish_kits.py" --dry-run }
Run "compliance kit dry run" { python "$app\kit-service\publish_kits.py" --compliance --kb $kb --dry-run }

Step "Publishing to demo"
Run "publishing the kits" { python "$app\kit-service\publish_kits.py" --target demo }
Run "publishing the compliance kits" { python "$app\kit-service\publish_kits.py" --compliance --kb $kb --target demo }

Step "Checking the result"
(Status).kits | ConvertTo-Json -Depth 4

if ($Build) {
  Step "Building, preflight and installer"
  # The app's own Python environment, rebuilt each time with the exact tested versions,
  # so nothing else installed on this PC can change what is tested.
  # Kept outside the app folder: the tests read that folder, and installed packages are not the app.
  $envDir = Join-Path $env:LOCALAPPDATA "build-env\$(Split-Path $app -Leaf)"
  $py = "$envDir\Scripts\python.exe"
  Run "creating the Python environment" { python -m venv --clear $envDir }
  Run "Python packages" { & $py -m pip install -q --disable-pip-version-check -r "$app\backend\requirements.txt" -c "$app\backend\constraints.txt" pip-audit==2.10.1 }
  Run "npm ci" { npm --prefix "$app\frontend" ci }
  Run "web build" { npm --prefix "$app\frontend" run build }
  Push-Location $app
  try { Run "preflight" { & $py preflight.py } } finally { Pop-Location }
  Push-Location "$app\installer"
  try {
    Run "installer files" { & $py build.py }
    Run "installer" { & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss }
  } finally { Pop-Location }
}
Write-Host "`nDone." -ForegroundColor Green
