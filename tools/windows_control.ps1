$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$req = [Console]::In.ReadToEnd() | ConvertFrom-Json
switch ($req.action) {
    'clipboard_read' { [Console]::Write((Get-Clipboard -Raw)) }
    'clipboard_write' { Set-Clipboard -Value ([string]$req.value) }
    'screenshot' {
        Add-Type -AssemblyName System.Windows.Forms,System.Drawing
        $bounds = [Windows.Forms.SystemInformation]::VirtualScreen
        $bmp = [Drawing.Bitmap]::new($bounds.Width,$bounds.Height)
        $graphics = [Drawing.Graphics]::FromImage($bmp)
        try {
            $graphics.CopyFromScreen($bounds.Left,$bounds.Top,0,0,$bounds.Size)
            $bmp.Save([string]$req.value,[Drawing.Imaging.ImageFormat]::Png)
        } finally { $graphics.Dispose(); $bmp.Dispose() }
    }
    'status' {
        $os = Get-CimInstance Win32_OperatingSystem
        $cpu = (Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
        $drive = Get-PSDrive -Name D
        $battery = Get-CimInstance Win32_Battery | Select-Object -First 1
        $message = "CPU $cpu percent. Free RAM $([math]::Round($os.FreePhysicalMemory/1MB,1)) GB. Free on D $([math]::Round($drive.Free/1GB,1)) GB."
        if ($battery) { $message += " Battery $($battery.EstimatedChargeRemaining) percent." }
        [Console]::Write($message)
    }
    {$_ -in @('volume','mute','unmute')} {
        Add-Type -Path (Join-Path $PSScriptRoot 'Volume.cs')
        [Volume]::Change($req.action,[int]$req.value)
    }
    default { throw 'Unknown Windows operation.' }
}
