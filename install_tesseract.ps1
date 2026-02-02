[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# Corrected URL (removed 'v')
$Url = "https://digi.bib.uni-mannheim.de/tesseract/tesseract-ocr-w64-setup-5.3.3.20231005.exe"
$InstallerPath = "tesseract-installer.exe"
$InstallDir = "$PSScriptRoot\tesseract"

Write-Host "Downloading Tesseract OCR installer from $Url..."
try {
    Invoke-WebRequest -Uri $Url -OutFile $InstallerPath -UseBasicParsing
}
catch {
    Write-Error "Download failed: $_"
    exit 1
}

if (Test-Path $InstallerPath) {
    Write-Host "Download complete. Installing Tesseract to $InstallDir..."
    # /S = Silent, /D = Install Directory
    $Process = Start-Process -FilePath $InstallerPath -ArgumentList "/S", "/D=$InstallDir" -PassThru -Wait

    if ($Process.ExitCode -eq 0) {
        Write-Host "Tesseract installed successfully!"
        Remove-Item $InstallerPath
    }
    else {
        Write-Host "Installation failed with exit code: $($Process.ExitCode)"
    }
}
else {
    Write-Host "Installer file not found!"
}
