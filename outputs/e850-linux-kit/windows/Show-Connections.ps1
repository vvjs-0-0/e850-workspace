$ErrorActionPreference = 'Stop'
Write-Output 'Serial ports (Linux ACM will usually get a different COM number from the UART):'
Get-CimInstance Win32_SerialPort | Select-Object DeviceID,Name,PNPDeviceID | Format-Table -AutoSize
Write-Output 'USB / Android / Linux / fastboot devices:'
Get-PnpDevice -PresentOnly | Where-Object {
    $_.FriendlyName -match 'Android|Exynos|E850|Fastboot|USB Serial|Linux|Gadget'
} | Select-Object Status,Class,FriendlyName,InstanceId | Format-Table -AutoSize
