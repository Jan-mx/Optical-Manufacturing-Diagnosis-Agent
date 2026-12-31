#requires -Version 7.3
. "$PSScriptRoot/common.ps1"
Push-Location -LiteralPath $root
try {
    dotnet restore Optical.slnx --locked-mode
    dotnet build Optical.slnx -c Release --no-restore
    dotnet test Optical.slnx -c Release --no-build
    dotnet run --project tests/Station.Smoke -c Release --no-build
    if (!(Test-Path -LiteralPath (Join-Path $root 'ai/diagnosis/uv.lock'))) {
        throw 'Missing ai/diagnosis/uv.lock.'
    }
    uv run --directory ai/diagnosis --locked --python 3.11 pytest -q
    uv run --project ai/diagnosis --locked --python 3.11 python -m pytest simulation -q
    if (!(Test-Path -LiteralPath (Join-Path $root 'apps/web/package-lock.json'))) {
        throw 'Missing apps/web/package-lock.json.'
    }
    # Use the native launcher so a failing npm step always stops the script.
    $npm = if ($IsWindows) { 'npm.cmd' } else { 'npm' }
    & $npm --prefix apps/web ci
    & $npm --prefix apps/web test
    & $npm --prefix apps/web run build
} finally {
    Pop-Location
}
