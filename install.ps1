<#
.SYNOPSIS
    Installs TikTok MP3 Converter for the current user. No admin rights needed.

.DESCRIPTION
    One-line install (Windows PowerShell):

        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/johnsif/tiktok-mp3-converter/main/install.ps1 | iex"

    The installer downloads the latest GitHub release zip, verifies its SHA-256
    checksum, extracts it to your user profile, creates Start Menu and Desktop
    shortcuts, registers an uninstaller in Settings > Apps, and starts the app.

    Optional environment variables:
        TIKTOK_MP3_INSTALL_DIR   install to a custom folder
        TIKTOK_MP3_NO_DESKTOP=1  skip the Desktop shortcut
        TIKTOK_MP3_NO_LAUNCH=1   do not start the app when done

    Local testing parameters (-ZipFile, -ChecksumsFile) are also supported.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = $(if ($env:TIKTOK_MP3_INSTALL_DIR) { $env:TIKTOK_MP3_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA 'Programs\TikTok MP3 Converter' }),
    [string]$ReleaseBaseUrl = 'https://github.com/johnsif/tiktok-mp3-converter/releases/latest/download',
    [string]$ZipFile = '',
    [string]$ChecksumsFile = '',
    [switch]$NoDesktopShortcut,
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$AppName = 'TikTok MP3 Converter'
$ExeName = 'TikTok MP3 Converter.exe'
$ZipName = 'TikTok-MP3-Converter-win64.zip'
$NoDesktop = $NoDesktopShortcut -or ($env:TIKTOK_MP3_NO_DESKTOP -eq '1')
$NoStart = $NoLaunch -or ($env:TIKTOK_MP3_NO_LAUNCH -eq '1')

function New-AppShortcut {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$TargetPath,
        [string]$Arguments = '',
        [string]$WorkingDirectory = '',
        [string]$Description = '',
        [string]$IconLocation = ''
    )
    $shell = New-Object -ComObject WScript.Shell
    try {
        $shortcut = $shell.CreateShortcut($Path)
        $shortcut.TargetPath = $TargetPath
        if ($Arguments) { $shortcut.Arguments = $Arguments }
        if ($WorkingDirectory) { $shortcut.WorkingDirectory = $WorkingDirectory }
        if ($Description) { $shortcut.Description = $Description }
        if ($IconLocation) { $shortcut.IconLocation = $IconLocation }
        $shortcut.Save()
    }
    finally {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
    }
}

if ([Environment]::OSVersion.Version.Major -lt 10) {
    throw 'TikTok MP3 Converter needs Windows 10 or Windows 11.'
}
if (-not [Environment]::Is64BitOperatingSystem) {
    throw 'TikTok MP3 Converter needs 64-bit Windows.'
}
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}
catch {
    # Newer runtimes already pick a modern TLS version.
}

$fullInstall = [IO.Path]::GetFullPath($InstallDir)
$pathRoot = [IO.Path]::GetPathRoot($fullInstall)
if ($fullInstall.TrimEnd('\') -eq $pathRoot.TrimEnd('\') -or $fullInstall -match '^[A-Za-z]:\\Windows(\\|$)') {
    throw "Refusing to install into the protected folder: $fullInstall"
}

Write-Host ''
Write-Host '  TikTok MP3 Converter - installer' -ForegroundColor Cyan
Write-Host '  ---------------------------------'

$work = Join-Path $env:TEMP ('tiktok-mp3-install-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work -Force | Out-Null

try {
    $zipPath = Join-Path $work $ZipName
    $isLocalZip = -not [string]::IsNullOrWhiteSpace($ZipFile)

    if ($isLocalZip) {
        if (-not (Test-Path -LiteralPath $ZipFile -PathType Leaf)) {
            throw "Local zip file not found: $ZipFile"
        }
        Copy-Item -LiteralPath $ZipFile -Destination $zipPath -Force
        if (-not $ChecksumsFile) {
            $sibling = Join-Path (Split-Path -Parent ([IO.Path]::GetFullPath($ZipFile))) 'SHA256SUMS.txt'
            if (Test-Path -LiteralPath $sibling -PathType Leaf) { $ChecksumsFile = $sibling }
        }
    }
    else {
        Write-Host '  Downloading the latest release...' -ForegroundColor Gray
        Invoke-WebRequest -Uri "$ReleaseBaseUrl/$ZipName" -OutFile $zipPath -UseBasicParsing
        if (-not $ChecksumsFile) {
            $ChecksumsFile = Join-Path $work 'SHA256SUMS.txt'
            Invoke-WebRequest -Uri "$ReleaseBaseUrl/SHA256SUMS.txt" -OutFile $ChecksumsFile -UseBasicParsing
        }
    }

    if ($ChecksumsFile) {
        if (-not (Test-Path -LiteralPath $ChecksumsFile -PathType Leaf)) {
            throw "Checksum file not found: $ChecksumsFile"
        }
        $pattern = '^[0-9a-fA-F]{64}\s+' + [regex]::Escape($ZipName) + '\s*$'
        $line = Get-Content -LiteralPath $ChecksumsFile | Where-Object { $_ -match $pattern } | Select-Object -First 1
        if (-not $line) {
            throw "No checksum for $ZipName was found in $ChecksumsFile."
        }
        $expected = ($line -split '\s+')[0].ToLowerInvariant()
        $actual = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expected) {
            throw 'The download failed its SHA-256 integrity check. Nothing was installed.'
        }
        Write-Host '  Checksum verified.' -ForegroundColor Green
    }
    elseif (-not $isLocalZip) {
        throw 'The release checksum file is missing. Nothing was installed.'
    }
    else {
        Write-Host '  Warning: local test install without a checksum file.' -ForegroundColor Yellow
    }

    $extract = Join-Path $work 'extract'
    Expand-Archive -LiteralPath $zipPath -DestinationPath $extract -Force
    $appFolder = Join-Path $extract $AppName
    if (-not (Test-Path -LiteralPath (Join-Path $appFolder $ExeName) -PathType Leaf)) {
        throw 'The downloaded archive does not contain the app executable.'
    }

    $running = Get-Process -Name $AppName -ErrorAction SilentlyContinue
    if ($running) {
        Write-Host '  Closing the running app before updating...' -ForegroundColor Gray
        $running | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 900
    }

    if (Test-Path -LiteralPath $fullInstall) {
        Get-ChildItem -LiteralPath $fullInstall -Force | Remove-Item -Recurse -Force
    }
    else {
        New-Item -ItemType Directory -Path $fullInstall -Force | Out-Null
    }
    Copy-Item -Path (Join-Path $appFolder '*') -Destination $fullInstall -Recurse -Force

    $exe = Join-Path $fullInstall $ExeName
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw 'The app files could not be copied into the install folder.'
    }

    # Files downloaded from the internet carry a "blocked" flag. Clear it so
    # the app and its bundled FFmpeg start cleanly for this user.
    Get-ChildItem -LiteralPath $fullInstall -Recurse -File | ForEach-Object {
        Unblock-File -LiteralPath $_.FullName -ErrorAction SilentlyContinue
    }

    $version = [string](Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
    if ([string]::IsNullOrWhiteSpace($version)) { $version = '1.1.0' }
    $uninstaller = Join-Path $fullInstall 'uninstall.ps1'

    if (-not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) {
        throw 'The uninstaller is missing from the archive.'
    }

    $startFolder = Join-Path ([Environment]::GetFolderPath('Programs')) $AppName
    New-Item -ItemType Directory -Path $startFolder -Force | Out-Null
    New-AppShortcut -Path (Join-Path $startFolder "$AppName.lnk") -TargetPath $exe `
        -WorkingDirectory $fullInstall -Description 'Convert TikTok links into MP3 files' -IconLocation "$exe,0"

    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    New-AppShortcut -Path (Join-Path $startFolder 'Uninstall.lnk') -TargetPath $powershell `
        -Arguments "-NoProfile -ExecutionPolicy Bypass -File `"$uninstaller`"" `
        -WorkingDirectory $fullInstall -Description "Uninstall $AppName" -IconLocation "$powershell,0"

    $desktop = [Environment]::GetFolderPath('Desktop')
    $desktopShortcut = Join-Path $desktop "$AppName.lnk"
    if ($NoDesktop) {
        Remove-Item -LiteralPath $desktopShortcut -Force -ErrorAction SilentlyContinue
    }
    else {
        New-AppShortcut -Path $desktopShortcut -TargetPath $exe `
            -WorkingDirectory $fullInstall -Description 'Convert TikTok links into MP3 files' -IconLocation "$exe,0"
    }

    $uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TikTokMP3Converter'
    if (Test-Path -LiteralPath $uninstallKey) {
        Remove-Item -LiteralPath $uninstallKey -Recurse -Force
    }
    New-Item -Path $uninstallKey -Force | Out-Null
    $sizeKb = [int]((Get-ChildItem -LiteralPath $fullInstall -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1KB)
    $uninstallCommand = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstaller`""
    New-ItemProperty -Path $uninstallKey -Name DisplayName -Value $AppName -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name DisplayVersion -Value $version -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name Publisher -Value 'johnsif' -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name DisplayIcon -Value "$exe,0" -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name InstallLocation -Value $fullInstall -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name UninstallString -Value $uninstallCommand -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name QuietUninstallString -Value "$uninstallCommand -Quiet" -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name InstallDate -Value (Get-Date -Format 'yyyyMMdd') -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name EstimatedSize -Value $sizeKb -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name NoModify -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name NoRepair -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $uninstallKey -Name URLInfoAbout -Value 'https://github.com/johnsif/tiktok-mp3-converter' -PropertyType String -Force | Out-Null

    Write-Host ''
    Write-Host "  Installed $AppName $version" -ForegroundColor Green
    Write-Host "  Location: $fullInstall"
    Write-Host '  Open it from the Start Menu or the Desktop shortcut.'
    Write-Host '  Uninstall it from Settings > Apps or the Start Menu folder.'
    Write-Host ''

    if (-not $NoStart) {
        Start-Process -FilePath $exe -WorkingDirectory $fullInstall
    }
}
finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
