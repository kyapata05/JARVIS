# A separate speaker lets the reminder clock run while the assistant waits for input.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
if ($request.notify -ne $false) {
    try {
        Add-Type -AssemblyName System.Windows.Forms,System.Drawing
        $icon = [Windows.Forms.NotifyIcon]::new()
        $icon.Icon = [Drawing.SystemIcons]::Information
        $icon.Visible = $true
        $icon.ShowBalloonTip(5000, 'JARVIS reminder', $request.text, [Windows.Forms.ToolTipIcon]::Info)
    } catch { [Console]::Error.WriteLine('Windows notification unavailable.') }
}
try {
    [System.Media.SystemSounds]::Asterisk.Play()
    if ($request.wave) {
        $audio = [IO.MemoryStream]::new([Convert]::FromBase64String($request.wave))
        $player = [System.Media.SoundPlayer]::new($audio)
        try { $player.PlaySync() }
        finally { $player.Dispose(); $audio.Dispose() }
        return
    }
    Add-Type -AssemblyName System.Speech
    $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    if ($request.voice) { $voice.SelectVoice($request.voice) }
    $voice.Speak($request.text)
} finally {
    if ($voice) { $voice.Dispose() }
    if ($icon) { $icon.Dispose() }
}
