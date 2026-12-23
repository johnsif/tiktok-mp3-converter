<#
.SYNOPSIS
    Uninstalls TikTok MP3 Converter for the current user.

.DESCRIPTION
    Removes the program files, shortcuts, and the entry in Settings > Apps.
    Your settings and downloaded MP3 files are kept unless you ask for them
    to be removed:

        powershell -NoProfile -ExecutionPolicy Bypass -File uninstall.ps1 -RemoveSettings -RemoveOutput

    -Quiet suppresses messages (used by the Settings > Apps uninstall).
#>
[CmdletBinding()]
param(
    [switch]$Quiet,
    [switch]$RemoveSettings,
    [switch]$RemoveOutput
)

$ErrorActionPreference = 'SilentlyContinue'

$AppName = 'TikTok MP3 Converter'
$InstallDir = $PSScriptRoot

if (-not $Quiet) {
    Write-Host ''
    Write-Host "  Uninstalling $AppName..." -ForegroundColor Cyan
}

Get-Process -Name $AppName -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 700

$desktopShortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) "$AppName.lnk"
Remove-Item -LiteralPath $desktopShortcut -Force -ErrorAction SilentlyContinue

$startFolder = Join-Path ([Environment]::GetFolderPath('Programs')) $AppName
Remove-Item -LiteralPath $startFolder -Recurse -Force -ErrorAction SilentlyContinue

Remove-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TikTokMP3Converter' -Recurse -Force -ErrorAction SilentlyContinue

if ($RemoveSettings) {
    $settingsDir = Join-Path $env:APPDATA 'TikTokMP3Converter'
    Remove-Item -LiteralPath $settingsDir -Recurse -Force -ErrorAction SilentlyContinue
}

if ($RemoveOutput) {
    $music = [Environment]::GetFolderPath('MyMusic')
    Remove-Item -LiteralPath (Join-Path $music 'TikTok MP3') -Recurse -Force -ErrorAction SilentlyContinue
}

if (-not $Quiet) {
    Write-Host '  Shortcuts and app registration removed.' -ForegroundColor Green
    if ($RemoveSettings) { Write-Host '  Saved settings removed.' }
    if ($RemoveOutput) { Write-Host '  Default output folder removed.' }
    if (-not $RemoveSettings -and -not $RemoveOutput) {
        Write-Host '  Your settings and downloaded MP3 files were left untouched.'
    }
    Write-Host "  Default output folder: $(Join-Path ([Environment]::GetFolderPath('MyMusic')) 'TikTok MP3')"
    Write-Host ''
}

# The uninstaller is running from the folder it deletes, so let a short-lived
# helper process remove the remaining files after this script exits.
if ($InstallDir -and (Test-Path -LiteralPath (Join-Path $InstallDir 'TikTok MP3 Converter.exe'))) {
    $escaped = $InstallDir.Replace("'", "''")
    $command = "Start-Sleep -Milliseconds 900; Remove-Item -LiteralPath '$escaped' -Recurse -Force -ErrorAction SilentlyContinue"
    Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $command
    ) | Out-Null
}
