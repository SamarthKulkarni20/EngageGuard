# Run from EngageGuard project root. Generates private links and serves static page on loopback.
param([ValidateSet(2,3,4)][int]$Participants=2, [string]$Base='http://127.0.0.1:8765/')
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv-livekit\Scripts\python.exe'
try {
    $env:LIVEKIT_URL = (Read-Host 'Enter WebSocket URL').Trim()
    $env:LIVEKIT_API_KEY = (Read-Host 'Enter API key').Trim()
    $secure = Read-Host 'Enter API secret' -AsSecureString
    $env:LIVEKIT_API_SECRET = ([System.Net.NetworkCredential]::new('', $secure)).Password
    & $python (Join-Path $PSScriptRoot 'meet_invites.py') --base $Base --participants $Participants
    if ($LASTEXITCODE -ne 0) { throw 'Invitation generation failed.' }
} finally {
    Remove-Item Env:LIVEKIT_URL,Env:LIVEKIT_API_KEY,Env:LIVEKIT_API_SECRET -ErrorAction SilentlyContinue
    Remove-Variable secure -ErrorAction SilentlyContinue
}
if ($Base -eq 'http://127.0.0.1:8765/') {
    Write-Host 'Leave this terminal running. Open P01 and P02 links in separate browser profiles. Ctrl+C stops local hosting.'
    & $python -m http.server 8765 --bind 127.0.0.1 --directory (Join-Path $PSScriptRoot 'meet')
}
