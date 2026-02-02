$Url = "https://nodejs.org/dist/v20.11.0/node-v20.11.0-win-x64.zip"
$ZipPath = "node.zip"
$DestPath = "node_temp"
$FinalPath = "node"

Write-Host "Downloading Node.js..."
Invoke-WebRequest -Uri $Url -OutFile $ZipPath

Write-Host "Extracting..."
Expand-Archive -Path $ZipPath -DestinationPath $DestPath -Force

Write-Host "Setting up..."
$SubFolder = Get-ChildItem -Path $DestPath | Select-Object -First 1
Move-Item -Path $SubFolder.FullName -Destination $FinalPath -Force

Remove-Item $ZipPath
Remove-Item $DestPath -Recurse -Force

Write-Host "Node.js installed locally to $FinalPath"
