$ErrorActionPreference = 'Stop'
$project=(Resolve-Path -LiteralPath $PSScriptRoot).Path
$python=(Get-Command python.exe -ErrorAction Stop).Source
$pythonw=Join-Path (Split-Path $python) 'pythonw.exe'
if(!(Test-Path -LiteralPath $pythonw)){throw 'Python for Windows is unavailable.'}
$launcher=Join-Path $project 'desktop_launcher.pyw'
$startup=[Environment]::GetFolderPath('Startup')
$link=Join-Path $startup 'JARVIS Desktop.lnk'
$shell=New-Object -ComObject WScript.Shell
$shortcut=$shell.CreateShortcut($link)
if((Test-Path -LiteralPath $link) -and $shortcut.Arguments -ne ('"'+$launcher+'"')){
    throw 'The JARVIS Desktop startup shortcut belongs to another installation.'
}
$shortcut.TargetPath=$pythonw
$shortcut.Arguments='"'+$launcher+'"'
$shortcut.WorkingDirectory=$project
$shortcut.Description='JARVIS tray, microphone controls and local dashboard'
$shortcut.WindowStyle=7
$shortcut.Save()
Start-Process -FilePath $link -WorkingDirectory $project -WindowStyle Hidden
Write-Output "Enabled sign-in startup: $link"
