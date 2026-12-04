param([switch]$Probe, [switch]$DeviceCheck, [switch]$Sample, [switch]$WakeCheck)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
try {
    Add-Type -AssemblyName System.Speech
    if ($Sample) {
        $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
        $wave = [IO.MemoryStream]::new()
        try {
            $voice.SetOutputToWaveStream($wave)
            $voice.Speak([Console]::In.ReadToEnd())
            $voice.SetOutputToNull()
            [Console]::Write([Convert]::ToBase64String($wave.ToArray()))
        } finally { $voice.Dispose(); $wave.Dispose() }
        return
    }
    Add-Type -Path (Join-Path $PSScriptRoot 'SpeechLoop.cs') -ReferencedAssemblies ([System.Speech.Synthesis.SpeechSynthesizer].Assembly.Location)
    $config = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot '../config.yaml') | ConvertFrom-Json
    $abortConfidence = if ($null -ne $config.abort_confidence) { $config.abort_confidence } else { $config.wake_confidence }
    $audio = [SpeechLoop]::new($config.voice, $Probe.IsPresent)
    if ($Probe) {
        foreach ($case in @(@('Jarvis','wake'), @('What is two plus two','command'), @('Jarvis what is two plus two','wake'), @('quiet','interrupt'), @('abort','interrupt'), @('stop listening','interrupt'))) {
            $heard = $audio.Probe($case[0], $case[1])
            [Console]::WriteLine($heard)
            if ($heard -ine $case[0]) { throw "Expected '$($case[0])' in the speech test." }
        }
        return
    }
    if ($DeviceCheck) { [Console]::WriteLine('Opened default microphone and speaker output.'); return }
    if ($WakeCheck) {
        [Console]::WriteLine('Say "Hey Jarvis" several times, pausing between attempts.')
        [Console]::WriteLine("Current wake sensitivity threshold: $($config.wake_confidence)")
        $until = [DateTime]::UtcNow.AddSeconds(22)
        while ([DateTime]::UtcNow -lt $until) {
            [Console]::WriteLine($audio.CheckWake(3, $config.wake_confidence))
        }
        return
    }
    # Only JSON replies from the parent process enter this loop.
    while ($line = [Console]::ReadLine()) {
        $request = $line | ConvertFrom-Json
        $value = ''
        switch ($request.mode) {
            'wake-audio' { $value = $audio.WakeAudio($config.wake_confidence) }
            'wake' { $value = $audio.Listen('wake', 3, $config.wake_confidence) }
            'command' { $value = $audio.Listen('command', $config.listen_seconds, 0.25) }
            'follow' { $value = $audio.Listen('command', $config.follow_up_seconds, 0.25) }
            'start-interrupt' { $audio.StartInterrupt() }
            'poll-interrupt' { $value = $audio.PollInterrupt($abortConfidence, $false) }
            'end-interrupt' { $value = $audio.PollInterrupt($abortConfidence, $true) }
            'abort-audio' { $value = $audio.AbortFromWave($request.text, 0.68) }
            'chime' { [System.Media.SystemSounds]::Asterisk.Play() }
            'speak' { $value = $audio.Speak($request.text, $abortConfidence) }
            'speak-wave' { $value = $audio.SpeakWave($request.text, $abortConfidence) }
        }
        [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{text=$value}))
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.GetBaseException().Message)
    exit 1
} finally {
    if ($audio) { $audio.Dispose() }
}
