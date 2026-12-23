& {
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format yyyyMMdd-HHmmss
git -C C:\paraplanner-demo checkout -q -- backend/app/res_local
foreach ($r in "C:\paraplanner-knowledgebase","C:\adviseriq-knowledgebase","C:\paraplanner-demo","C:\adviseriq-demo","C:\adviseriq-admin") {
  if (git -C $r status --porcelain) {
    git -C $r stash push -q -u -m "set-aside-$stamp"
    if ($LASTEXITCODE) { throw "Could not set aside changes in $r" }
    Write-Host "Set aside local changes in $r" -ForegroundColor Yellow
  }
  git -C $r checkout -q main
  if ($LASTEXITCODE) { throw "Could not switch $r to main" }
  git -C $r pull -q --ff-only origin main
  if ($LASTEXITCODE) { throw "Could not update $r" }
  if (git -C $r ls-files --eol | Select-String '^i/lf\s+w/crlf') {
    git -C $r rm -r -q --cached .
    git -C $r reset -q --hard
    Write-Host "Rewrote line endings in $r"
  }
}
powershell -ExecutionPolicy Bypass -File C:\paraplanner-demo\publish-demo.ps1 -Build
if ($LASTEXITCODE) { throw "Stopped at the first app" }
powershell -ExecutionPolicy Bypass -File C:\adviseriq-demo\publish-demo.ps1 -Build
}
