param(
    [string]$Projekt = (Join-Path $PSScriptRoot '..\Entwurfsbegehung\Entwurfsbegehung.uproject'),
    [string]$Karte = '/Game/Scheessel_Garten/Gartenrundgang',
    [string]$Editor = (Join-Path $env:USERPROFILE 'Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe'),
    [string]$Spiel,
    [int]$Breite = 1920,
    [int]$Hoehe = 1080,
    [ValidateSet('15Mbit','20Mbit','Lokalreferenz')]
    [string]$Streamprofil = '15Mbit',
    [switch]$Heimnetz,
    [switch]$OhneBrowser,
    [switch]$AdaptiverPuffer,
    # zusaetzliche Konsolenbefehle beim Start, z. B. fuer Messungen: -Befehle 'CsvProfile frames=1800'
    [string[]]$Befehle = @(),
    # AMD FSR 4 als Kantenglaettung bei voller Aufloesung statt Unreals TSR (Plugin muss in der Engine installiert sein)
    [switch]$FSR
)
# Startet die Entwurfsbegehung: Begehungsserver (Signalling + Steuerungsuebergabe) und Unreal als Streamer.
$ErrorActionPreference = 'Stop'
$minBitrate = 2000000; $startBitrate = 8000000; $maxBitrate = 15000000; $encoderMinQuality = 0
if ($Streamprofil -eq '20Mbit') { $maxBitrate = 20000000 }
elseif ($Streamprofil -eq 'Lokalreferenz') { $encoderMinQuality = 50; $minBitrate = 1000000; $startBitrate = 35000000; $maxBitrate = 120000000 }

$node = (Get-Command node.exe).Source
$laufzeit = Join-Path $PSScriptRoot 'Laufzeit'
$null = New-Item -ItemType Directory -Force $laufzeit
$infrastruktur = Join-Path $laufzeit 'PixelStreamingInfrastructure-UE5.8-0.1.0'

if (-not (Test-Path (Join-Path $infrastruktur 'SignallingWebServer/www/player.html'))) {
    Write-Host 'Epics Pixel-Streaming-Infrastruktur UE5.8-0.1.0 wird einmalig eingerichtet.'
    $zip = Join-Path $laufzeit 'UE5.8-0.1.0.zip'
    if (-not (Test-Path $zip)) {
        Invoke-WebRequest -UseBasicParsing -OutFile $zip `
            -Uri 'https://github.com/EpicGames/PixelStreamingInfrastructure/releases/download/UE5.8-0.1.0/UE5.8-0.1.0.zip'
    }
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne '215A6791D2A3AB3F7E50152CFD75C5584F69CB30721668CCAA9C3C469819F1C3') {
        throw 'Die Prüfsumme der Epic-Distribution stimmt nicht.'
    }
    Expand-Archive $zip -DestinationPath $laufzeit -Force
    Push-Location $infrastruktur
    try {
        & npm.cmd ci --workspace Common --workspace Signalling --workspace SignallingWebServer --workspace Frontend/library --workspace Frontend/ui-library --workspace Frontend/implementations/typescript --ignore-scripts --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'npm ci fehlgeschlagen.' }
        & npm.cmd run build:all:cjs
        if ($LASTEXITCODE -ne 0) { throw 'Epic-Frontend konnte nicht gebaut werden.' }
    } finally { Pop-Location }
}

$config = Get-Content -Raw (Join-Path $PSScriptRoot 'Sitzung.json') | ConvertFrom-Json
foreach ($port in @($config.player_port, $config.streamer_port)) {
    $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Any, [int]$port)
    try { $probe.Start() } catch { throw "Port $port ist belegt. Läuft die Begehung schon?" } finally { $probe.Stop() }
}

if ($Spiel) {
    $engineExe = (Resolve-Path $Spiel).Path
    $inner = Join-Path (Split-Path $engineExe) 'Entwurfsbegehung/Binaries/Win64/Entwurfsbegehung.exe'
    if (Test-Path $inner) { $engineExe = $inner }
    $engineWorkDir = Split-Path $engineExe
    $gamePrefix = @($Karte)
} else {
    $Projekt = (Resolve-Path $Projekt).Path
    $engineExe = (Resolve-Path $Editor).Path
    $engineWorkDir = Split-Path $Projekt
    $mapFile = Join-Path $engineWorkDir ('Content/' + $Karte.Substring(6) + '.umap')
    if (-not (Test-Path $mapFile)) { throw "Level fehlt: $mapFile" }
    $gamePrefix = @(('"{0}"' -f $Projekt), $Karte, '-game')
}

# Gemeinsamer Schluessel fuer die Steuerungsmarken (Server <-> Unreal) und Moderationscode, je Start neu
$bytes = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$schluessel = -join ($bytes | ForEach-Object { $_.ToString('x2') })
$modBytes = New-Object byte[] 4; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($modBytes)
$moderator = -join ($modBytes | ForEach-Object { $_.ToString('x2') })
$engineLog = Join-Path $laufzeit 'Unreal-Stream.log'
if (Test-Path $engineLog) { Remove-Item $engineLog }

$env:BEGEHUNG_SCHLUESSEL = $schluessel
$env:BEGEHUNG_MODERATOR = $moderator
$env:BEGEHUNG_BIND = if ($Heimnetz) { '0.0.0.0' } else { '127.0.0.1' }
$env:BEGEHUNG_LOG = $engineLog

$serverLog = Join-Path $laufzeit 'Begehungsserver.log'
$serverProcess = $null; $engineProcess = $null
try {
    $serverProcess = Start-Process -FilePath $node -WindowStyle Hidden -PassThru -WorkingDirectory $laufzeit `
        -RedirectStandardOutput $serverLog -RedirectStandardError (Join-Path $laufzeit 'Begehungsserver-Fehler.log') `
        -ArgumentList @(('"{0}"' -f (Join-Path $PSScriptRoot 'Begehungsserver.cjs')), ('"{0}"' -f $infrastruktur))
    $bereit = $false
    for ($i = 0; $i -lt 50 -and -not $bereit; $i++) {
        if ($serverProcess.HasExited) { throw 'Begehungsserver vorzeitig beendet, siehe Laufzeit/Begehungsserver-Fehler.log.' }
        try { $bereit = (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$($config.player_port)/sitzung/bereit" -TimeoutSec 2).StatusCode -eq 200 }
        catch { Start-Sleep -Milliseconds 200 }
    }
    if (-not $bereit) { throw 'Begehungsserver antwortet nicht.' }

    $diagnose = @('r.ScreenPercentage','r.DynamicGlobalIlluminationMethod','r.Lumen.HardwareRayTracing','r.MotionBlur.Amount',
        'PixelStreaming2.InputController','PixelStreaming2.WebRTC.MaxBitrate','PixelStreaming2.Encoder.QualityPreset','t.MaxFPS')
    $startCommands = @('PixelStreaming2.InputController Any','t.MaxFPS 60','PixelStreaming2.WebRTC.Fps 60',
        'r.MotionBlur.Amount 0','r.SceneColorFringeQuality 0','r.Tonemapper.GrainQuantization 0') + $diagnose
    if (-not $Spiel) { $startCommands = @('Editor.AsyncAssetCompilationFinishAll') + $startCommands }
    if ($FSR) { $startCommands += @('r.FidelityFX.FSR.QualityMode 0','r.FidelityFX.FSR.Enabled 1') }
    $startCommands += $Befehle
    $engineArgs = $gamePrefix + @(
        '-EnablePlugins=PixelStreaming2','-DisablePlugins=ModelContextProtocol',
        '-RenderOffscreen','-AudioMixer','-NoSplash','-Unattended','-ForceRes',"-ResX=$Breite","-ResY=$Hoehe",
        "-PixelStreamingURL=ws://127.0.0.1:$($config.streamer_port)","-PixelStreamingID=$($config.streamer_id)",
        '-PixelStreamingEncoderCodec=H264','-PixelStreamingEncoderQualityPreset=HighQuality',
        "-PixelStreamingEncoderMinQuality=$encoderMinQuality","-PixelStreamingWebRTCMinBitrate=$minBitrate",
        "-PixelStreamingWebRTCStartBitrate=$startBitrate","-PixelStreamingWebRTCMaxBitrate=$maxBitrate",
        "-BegehungSchluessel=$schluessel",
        ('-ExecCmds="{0}"' -f ($startCommands -join ',')),
        ('-ABSLOG="{0}"' -f $engineLog)
    )
    if (-not $AdaptiverPuffer) { $engineArgs += ('-CmdLineFile="{0}"' -f (Resolve-Path (Join-Path $PSScriptRoot 'Wiedergabe.txt')).Path) }
    $engineProcess = Start-Process -FilePath $engineExe -ArgumentList $engineArgs -WorkingDirectory $engineWorkDir -WindowStyle Hidden -PassThru
    Write-Host 'Unreal lädt die Karte und stellt Shader fertig (beim ersten Start einige Minuten) …'

    $streamBereit = $false
    for ($i = 0; $i -lt 1200 -and -not $streamBereit; $i++) {
        if ($engineProcess.HasExited -or $serverProcess.HasExited) { throw 'Sitzung vor der Anmeldung von Unreal beendet. Siehe Laufzeit/Unreal-Stream.log.' }
        $streamBereit = (Invoke-RestMethod "http://127.0.0.1:$($config.player_port)/sitzung/bereit" -TimeoutSec 2).bereit
        if (-not $streamBereit) { Start-Sleep -Milliseconds 500 }
    }
    if (-not $streamBereit) { throw 'Unreal hat sich nicht innerhalb von zehn Minuten angemeldet.' }

    $query = "?AutoConnect=true&AutoPlayVideo=true&StartVideoMuted=true&StreamerId=$($config.streamer_id)"
    $lokal = "http://127.0.0.1:$($config.player_port)/$query"
    Write-Host ''
    Write-Host "Begehung:   $lokal"
    Write-Host "Moderation: $lokal&moderator=$moderator"
    if ($Heimnetz) {
        $ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -in 'Dhcp','Manual' -and $_.IPAddress -notlike '169.*' } | Select-Object -ExpandProperty IPAddress
        foreach ($ip in $ips) { Write-Host "Im Heimnetz: http://$($ip):$($config.player_port)/$query" }
    }
    Write-Host "Video je Browser höchstens $($maxBitrate / 1000000) Mbit/s, bis zu $($config.max_players) Browser. Beenden mit Strg+C."
    if (-not $OhneBrowser) { Start-Process "$lokal&moderator=$moderator" }
    while (-not $engineProcess.HasExited -and -not $serverProcess.HasExited) { Start-Sleep -Milliseconds 750 }
} finally {
    foreach ($p in @($engineProcess, $serverProcess)) { if ($p -and -not $p.HasExited) { $p.Kill() } }
}
