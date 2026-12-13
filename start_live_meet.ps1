param([ValidateSet(2,3,4)][int]$Participants=2,[ValidateRange(15,300)][int]$Interval=60,[ValidateRange(1,30)][int]$Minutes=15,[string]$Base='http://127.0.0.1:8765/')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
try {
    $env:LIVEKIT_URL=(Read-Host 'Enter WebSocket URL').Trim()
    $env:LIVEKIT_API_KEY=(Read-Host 'Enter API key').Trim()
    $secure=Read-Host 'Enter API secret' -AsSecureString
    $env:LIVEKIT_API_SECRET=([System.Net.NetworkCredential]::new('', $secure)).Password
    & .\.venv-livekit\Scripts\python.exe .\livekit_analyzer.py --participants $Participants --interval $Interval --minutes $Minutes --base $Base
    if ($LASTEXITCODE -ne 0) { throw 'Live meeting analyzer failed.' }
} finally {
    Remove-Item Env:LIVEKIT_URL,Env:LIVEKIT_API_KEY,Env:LIVEKIT_API_SECRET -ErrorAction SilentlyContinue
    Remove-Variable secure -ErrorAction SilentlyContinue
}
