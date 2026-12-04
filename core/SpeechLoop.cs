using System;
using System.IO;
using System.Globalization;
using System.Speech.Recognition;
using System.Speech.Synthesis;
using System.Threading;
using System.Diagnostics;
using System.Media;

// The recognizer only enables grammars appropriate to the current listening state.
public sealed class SpeechLoop : IDisposable
{
    readonly SpeechRecognitionEngine engine;
    readonly SpeechSynthesizer speaker = new SpeechSynthesizer();
    readonly Grammar wake, combined, stop, math, wakeMath;
    readonly bool useDefaultInput;
    readonly DictationGrammar dictation = new DictationGrammar();
    readonly ManualResetEvent finished = new ManualResetEvent(false);
    RecognitionResult result;
    Exception failure;
    int peakLevel;
    float rejectedConfidence;
    bool watchingInterrupt;

    public SpeechLoop(string voice, bool test)
    {
        useDefaultInput = !test;
        var culture = CultureInfo.GetCultureInfo("en-US");
        engine = new SpeechRecognitionEngine(culture);
        var prefix = new Choices("Jarvis", "Hey Jarvis");
        var words = new GrammarBuilder { Culture = culture };
        words.Append(prefix);
        wake = new Grammar(words);
        var calculation = new GrammarBuilder { Culture = culture };
        calculation.Append(new Choices("what is", "what's", "calculate"), 0, 1);
        var numbers = new Choices("zero", "one", "two", "three", "four", "five",
                                  "six", "seven", "eight", "nine", "ten");
        calculation.Append(numbers);
        calculation.Append(new Choices("plus", "minus", "times"));
        calculation.Append(numbers);
        math = new Grammar(calculation) { Priority = 1 };
        var prefixed = new GrammarBuilder { Culture = culture };
        prefixed.Append(prefix);
        prefixed.Append(calculation);
        wakeMath = new Grammar(prefixed) { Priority = 1 };
        words.AppendDictation();
        combined = new Grammar(words);
        var stops = new GrammarBuilder { Culture = culture };
        stops.Append(new Choices("Jarvis stop", "quiet", "stop", "abort", "Jarvis abort",
                                 "Hey Jarvis abort", "stop listening", "end conversation"));
        stop = new Grammar(stops) { Priority = 1 };
        foreach (var grammar in new Grammar[] { wake, combined, dictation, stop, math, wakeMath })
            engine.LoadGrammar(grammar);
        engine.AudioLevelUpdated += (sender, evt) => peakLevel = Math.Max(peakLevel, evt.AudioLevel);
        engine.SpeechRecognitionRejected += (sender, evt) => {
            if (evt.Result != null) rejectedConfidence = Math.Max(rejectedConfidence, evt.Result.Confidence);
        };
        engine.RecognizeCompleted += (sender, evt) => {
            failure = evt.Error;
            result = failure == null && !evt.Cancelled ? evt.Result : null;
            finished.Set();
        };
        if (voice.Length > 0) speaker.SelectVoice(voice);
        if (!test) {
            engine.SetInputToDefaultAudioDevice();
            speaker.SetOutputToDefaultAudioDevice();
        }
    }

    void Mode(string mode)
    {
        wake.Enabled = combined.Enabled = wakeMath.Enabled = mode == "wake";
        dictation.Enabled = math.Enabled = mode == "command";
        stop.Enabled = mode == "interrupt";
        engine.EndSilenceTimeout = TimeSpan.FromMilliseconds(stop.Enabled ? 250 : 650);
        engine.EndSilenceTimeoutAmbiguous = TimeSpan.FromMilliseconds(stop.Enabled ? 350 : 900);
    }

    void Begin(double seconds)
    {
        peakLevel = 0;
        rejectedConfidence = 0;
        finished.Reset();
        engine.InitialSilenceTimeout = TimeSpan.FromSeconds(seconds);
        engine.RecognizeAsync(RecognizeMode.Single);
    }

    void Finish()
    {
        if (!finished.WaitOne(0)) {
            engine.RecognizeAsyncCancel();
            if (!finished.WaitOne(2000)) throw new TimeoutException("Speech engine timed out.");
        }
        if (failure != null) throw failure;
    }

    public string WakeAudio(double confidence)
    {
        string text = Listen("wake", 3, confidence);
        if (text == "" || text.Equals("Jarvis", StringComparison.OrdinalIgnoreCase) ||
            text.Equals("Hey Jarvis", StringComparison.OrdinalIgnoreCase)) return text;
        if (result.Audio == null) return "Jarvis";
        using (var wave = new MemoryStream()) {
            result.Audio.WriteToWaveStream(wave);
            return "wav:" + Convert.ToBase64String(wave.ToArray());
        }
    }

    public string Listen(string mode, double seconds, double confidence)
    {
        Mode(mode);
        Begin(seconds);
        finished.WaitOne(TimeSpan.FromSeconds(seconds + 12));
        Finish();
        return result != null && result.Confidence >= confidence ? result.Text : "";
    }

    // Inspect wake-word recognition without handing any words to the command router.
    public string CheckWake(double seconds, double threshold)
    {
        string heard = Listen("wake", seconds, threshold);
        double confidence = result != null ? result.Confidence : rejectedConfidence;
        string match = result == null ? "no match" :
                       (result.Grammar == wake ? "wake phrase" : "wake and command");
        return String.Format(CultureInfo.InvariantCulture,
            "Input peak {0}%, {1}, confidence {2:F2}, accepted {3}",
            peakLevel, match, confidence, heard.Length != 0 ? "yes" : "no");
    }

    string ListenWhilePlaying(Func<bool> playing, double confidence)
    {
        Mode("interrupt");
        while (playing()) {
            Begin(1);
            while (playing() && !finished.WaitOne(40)) { }
            Finish();
            if (result != null && result.Confidence >= confidence) {
                return IsAbort(result.Text) ? "abort" : "interrupted";
            }
        }
        return "";
    }

    static bool IsAbort(string text)
    {
        return text.EndsWith("abort", StringComparison.OrdinalIgnoreCase) ||
               text.Equals("stop listening", StringComparison.OrdinalIgnoreCase) ||
               text.Equals("end conversation", StringComparison.OrdinalIgnoreCase);
    }

    public void StartInterrupt()
    {
        Mode("interrupt");
        Begin(3);
        watchingInterrupt = true;
    }

    public string PollInterrupt(double confidence, bool end)
    {
        if (!watchingInterrupt || (!end && !finished.WaitOne(0))) return "";
        Finish();
        watchingInterrupt = false;
        if (result != null && result.Confidence >= confidence && IsAbort(result.Text)) return "abort";
        if (!end) StartInterrupt();
        return "";
    }

    public string AbortFromWave(string packet, double confidence)
    {
        using (var wave = new MemoryStream(Convert.FromBase64String(packet))) {
            engine.SetInputToWaveStream(wave);
            try {
                string heard = Listen("interrupt", 2, confidence);
                return IsAbort(heard) ? "abort" : "";
            } finally {
                if (useDefaultInput) engine.SetInputToDefaultAudioDevice();
                else engine.SetInputToNull();
            }
        }
    }

    public string Speak(string text, double confidence)
    {
        var prompt = speaker.SpeakAsync(text);
        string interruption = ListenWhilePlaying(() => !prompt.IsCompleted, confidence);
        if (interruption.Length > 0) speaker.SpeakAsyncCancelAll();
        return interruption;
    }

    public string SpeakWave(string packet, double confidence)
    {
        int split = packet.IndexOf(':');
        int milliseconds = int.Parse(packet.Substring(0, split), CultureInfo.InvariantCulture);
        using (var wave = new MemoryStream(Convert.FromBase64String(packet.Substring(split + 1))))
        using (var player = new SoundPlayer(wave)) {
            player.Load();
            player.Play();
            var timer = Stopwatch.StartNew();
            try { return ListenWhilePlaying(() => timer.ElapsedMilliseconds < milliseconds + 100, confidence); }
            finally { player.Stop(); }
        }
    }

    // Exercise the same Windows synthesizer and recognizer without opening a microphone.
    public string Probe(string text, string mode)
    {
        using (var wave = new MemoryStream()) {
            speaker.SetOutputToWaveStream(wave);
            speaker.Speak(text);
            speaker.SetOutputToNull();
            wave.Position = 0;
            engine.SetInputToWaveStream(wave);
            try { return Listen(mode, 3, 0.0); }
            finally { engine.SetInputToNull(); }
        }
    }

    public void Dispose()
    {
        engine.Dispose();
        speaker.Dispose();
        finished.Dispose();
    }
}
