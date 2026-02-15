param(
  [string]$Repo = "",
  [string]$EnvPath = ".env",
  [string]$GhPath = "C:\Program Files\GitHub CLI\gh.exe"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $GhPath)) {
  throw "GitHub CLI not found at '$GhPath'. Install it or pass -GhPath."
}

if (-not (Test-Path $EnvPath)) {
  throw "Env file not found: '$EnvPath'"
}

function Get-EnvValue([hashtable]$map, [string]$key) {
  if (-not $map.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($map[$key])) {
    throw "Missing '$key' in $EnvPath"
  }
  return $map[$key]
}

# Minimal .env parser: KEY=VALUE (optionally quoted)
$envMap = @{}
Get-Content $EnvPath | ForEach-Object {
  $line = $_.Trim()
  if ($line.Length -eq 0) { return }
  if ($line.StartsWith("#")) { return }
  if ($line -notmatch "^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$") { return }

  $k = $Matches[1]
  $v = $Matches[2].Trim()
  if ($v.StartsWith('"') -and $v.EndsWith('"') -and $v.Length -ge 2) {
    $v = $v.Substring(1, $v.Length - 2)
  }
  $envMap[$k] = $v
}

$required = @(
  "GOOGLE_CLIENT_ID",
  "GOOGLE_CLIENT_SECRET",
  "GOOGLE_REFRESH_TOKEN",
  "BLOGGER_BLOG_ID"
)

Write-Host "Setting GitHub Actions secrets from $EnvPath"
Write-Host "Required: $($required -join ', ')"

if ($Repo -ne "") {
  & $GhPath repo set-default $Repo | Out-Null
}

foreach ($name in $required) {
  $val = Get-EnvValue $envMap $name
  # Do not echo values.
  & $GhPath secret set $name --body $val | Out-Null
  Write-Host "OK: $name"
}

Write-Host "Done. (KIS_* secrets are optional; set them the same way if you add them to .env)"
