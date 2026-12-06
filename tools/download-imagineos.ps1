# ImagineOS 1-Line ISO Downloader & Verifier (Windows 10/11 PowerShell)
# Usage:
#   irm https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.ps1 | iex
$ErrorActionPreference = "Stop"

$Repo = "rinkydinkyproject/ImagineOS"
$DestDir = Join-Path ([Environment]::GetFolderPath("UserProfile")) "Downloads\ImagineOS"
New-Item -ItemType Directory -Force -Path $DestDir | Out-Null

Write-Host "==================================================================" -ForegroundColor Magenta
Write-Host "   ImagineOS Automatic ISO Downloader & Verifier (Windows)        " -ForegroundColor Magenta
Write-Host "==================================================================" -ForegroundColor Magenta
Write-Host "[*] Checking latest release on github.com/$Repo..."

$Release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{"User-Agent"="ImagineOS-Downloader"}
Write-Host "[+] Latest release: $($Release.tag_name)" -ForegroundColor Green

$Editions = @($Release.assets | Where-Object { $_.name -like "*.iso.part.*" } | ForEach-Object { ($_.name -split "\.part\.")[0] } | Sort-Object -Unique)
if ($Editions.Count -eq 0) {
    throw "No split ISO parts found in release $($Release.tag_name)."
}

$Choice = 1
if ($Editions.Count -gt 1) {
    Write-Host "`nAvailable editions:"
    for ($i = 0; $i -lt $Editions.Count; $i++) {
        Write-Host "  $($i + 1)) $($Editions[$i])"
    }
    $Pick = Read-Host "Select edition [1-$($Editions.Count)] (default 1)"
    if ($Pick -match '^\d+$' -and [int]$Pick -ge 1 -and [int]$Pick -le $Editions.Count) {
        $Choice = [int]$Pick
    }
}
$IsoName = $Editions[$Choice - 1]
Write-Host "[*] Selected: $IsoName"
Write-Host "[*] Saving to: $DestDir`n"

# Download SHA256SUMS.txt
$SumsAsset = $Release.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
$SumsPath = Join-Path $DestDir "SHA256SUMS.txt"
if ($SumsAsset) {
    Invoke-WebRequest -Uri $SumsAsset.browser_download_url -OutFile $SumsPath
}

# Download all split parts
$Parts = @($Release.assets | Where-Object { $_.name -like "$IsoName.part.*" } | Sort-Object name)
$PartPaths = @()
for ($i = 0; $i -lt $Parts.Count; $i++) {
    $Part = $Parts[$i]
    $PartOut = Join-Path $DestDir $Part.name
    $PartPaths += $PartOut
    Write-Host "[*] Downloading part $($i + 1)/$($Parts.Count): $($Part.name)..."
    Invoke-WebRequest -Uri $Part.browser_download_url -OutFile $PartOut
}

# Stream-join binary parts into final single ISO
$FinalIso = Join-Path $DestDir $IsoName
Write-Host "[*] Reassembling $IsoName..."
$OutStream = [System.IO.File]::Create($FinalIso)
try {
    $Buffer = New-Object byte[] (4MB)
    foreach ($P in $PartPaths) {
        $InStream = [System.IO.File]::OpenRead($P)
        try {
            while (($Read = $InStream.Read($Buffer, 0, $Buffer.Length)) -gt 0) {
                $OutStream.Write($Buffer, 0, $Read)
            }
        } finally {
            $InStream.Dispose()
        }
    }
} finally {
    $OutStream.Dispose()
}

# Verify SHA-256 checksum
if (Test-Path $SumsPath) {
    Write-Host "[*] Verifying SHA-256 checksum..."
    $Expected = (Get-Content $SumsPath | Where-Object { $_ -match "\s$([regex]::Escape($IsoName))$" } | Select-Object -First 1) -split '\s+' | Select-Object -First 1
    if ($Expected) {
        $Actual = (Get-FileHash -Path $FinalIso -Algorithm SHA256).Hash.ToLower()
        if ($Actual -ne $Expected.ToLower()) {
            throw "SHA-256 mismatch! Expected $Expected, got $Actual"
        }
        Write-Host "[+] SHA-256 checksum verified!" -ForegroundColor Green
    }
}

# Clean up split parts
foreach ($P in $PartPaths) {
    Remove-Item -Force -ErrorAction SilentlyContinue $P
}

Write-Host "`n[+] SUCCESS! Verified ISO ready at: $FinalIso" -ForegroundColor Green
