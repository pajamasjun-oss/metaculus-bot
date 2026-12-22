# Run the bot locally with this folder's own Python (.venv). Does NOT touch PATH.
# Examples:
#   .\run_local.ps1 --mode test_questions --dry-run
#   .\run_local.ps1 --mode minibench
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
& "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\bot.py" @args
exit $LASTEXITCODE
