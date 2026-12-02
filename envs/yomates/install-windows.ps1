# Node and cua-driver 0.34.0, from the zips the install downloaded and checked, in node\ and cua\ beside the driver:
# yomates-hands-win looks for cua-driver.exe in ..\cua from its own folder.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Expand-Archive -Force -Path "$env:PREFIX\node.zip" -DestinationPath "$env:PREFIX\unpacked"
Move-Item "$env:PREFIX\unpacked\node-v22.23.4-win-x64" "$env:PREFIX\node"
Expand-Archive -Force -Path "$env:PREFIX\cua-driver.zip" -DestinationPath "$env:PREFIX\cua"
Remove-Item -Recurse "$env:PREFIX\unpacked", "$env:PREFIX\node.zip", "$env:PREFIX\cua-driver.zip"
foreach ($program in 'node\node.exe', 'cua\cua-driver.exe', 'hands-win\yomates-hands-win.exe') {
    if (-not (Test-Path "$env:PREFIX\$program")) { throw "no $program" }
}
