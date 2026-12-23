# Written by analyze.py replay. Gradle does not run from Claude's shell: run this in a normal terminal:
#   powershell -ExecutionPolicy Bypass -File "C:\Users\larry\VS Code\2027Robot\docs\experiments\vision\pose-solver-comparison\attempts\2026-12-22-2\replay.ps1"
# Each replay writes <log>_sim.wpilog next to its log (with ReplayOutputs/PoseSolvers/...). Then run analyze.py.
$ErrorActionPreference = 'Stop'
Push-Location 'C:\Users\larry\VS Code\2027Robot'
try {
    foreach ($log in @('C:\Users\larry\VS Code\2027Robot\logs\akit_26-12-23_01-00-12.wpilog')) {
        $sim = $log -replace '\.wpilog$', '_sim.wpilog'
        if (Test-Path $sim) { Remove-Item $sim }
        Write-Host "replaying $log"
        $env:AKIT_LOG_PATH = $log
        & .\gradlew.bat simulateJava
        if ($LASTEXITCODE -ne 0) { throw "replay failed for $log" }
        if (-not (Test-Path $sim)) { throw "no $sim written" }
    }
} finally {
    Remove-Item Env:AKIT_LOG_PATH -ErrorAction SilentlyContinue
    Pop-Location
}
