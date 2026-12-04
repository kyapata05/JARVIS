"""Local microphone capture and English Whisper transcription. Audio stays in RAM."""
import base64
import io
import math
import os
import re
import sys
import wave
from collections import deque
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "data" / "speech"
SAMPLE_RATE = 16000
FRAME_SAMPLES = 512
FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
END_SILENCE = 0.48


class Transcriber:
    def __init__(self, config):
        sys.path.insert(0, str(ASSETS / "packages"))
        os.environ.setdefault("HF_HOME", str(ASSETS / "cache"))
        import numpy
        import sounddevice
        from ctranslate2 import StorageView
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer
        from faster_whisper.transcribe import get_suppressed_tokens
        from faster_whisper.vad import get_vad_model
        self.np, self.audio = numpy, sounddevice
        self.storage_view = StorageView
        self.device = config.get("microphone_device")
        self.timeout = config["listen_seconds"]
        self.model = WhisperModel(str(ASSETS / "small.en"),device="cpu",compute_type="int8",
                                  cpu_threads=4, local_files_only=True)
        self.tokenizer = Tokenizer(self.model.hf_tokenizer, self.model.model.is_multilingual,
                                   task="transcribe", language="en")
        self.prompt = self.model.get_prompt(self.tokenizer, [], without_timestamps=True)
        self.suppressed_tokens = get_suppressed_tokens(self.tokenizer, (-1,))
        self.vad = get_vad_model().session
        self.confidence = None

    def decode(self, audio):
        # The Windows wake bridge and audio tests supply PCM WAV in memory.
        with wave.open(audio, "rb") as wav:
            if wav.getsampwidth() != 2:
                raise ValueError("Expected 16-bit microphone audio.")
            rate = wav.getframerate()
            samples = self.np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            samples = samples.reshape(-1,wav.getnchannels()).mean(axis=1) / 32768.0
        if rate != SAMPLE_RATE and samples.size:
            samples = self.np.interp(self.np.arange(0, len(samples), rate / SAMPLE_RATE),
                                     self.np.arange(len(samples)), samples)
        return self.decode_samples(samples)

    def decode_samples(self, samples):
        self.confidence = None
        np = self.np
        if not samples.size:
            return ""
        peak = np.max(np.abs(samples))
        if peak < .001:
            return ""
        samples = (samples * min(12.0, max(1.0, .35 / peak))).astype("float32")
        if len(samples) > 29 * SAMPLE_RATE:
            segments, _ = self.model.transcribe(samples, language="en", beam_size=1, temperature=0,
                condition_on_previous_text=False, without_timestamps=True)
            return " ".join(s.text.strip() for s in segments if s.avg_logprob >= -1).strip(" .!?")
        # The normal Whisper pipeline pads to 30 seconds even for a single word.
        # Use a shorter input with enough trailing context for short phrases like "abort".
        padding = max(SAMPLE_RATE // 2, 8 * SAMPLE_RATE - len(samples))
        mel = self.model.feature_extractor(np.pad(samples, (0, padding)))
        inputs = self.storage_view.from_array(np.ascontiguousarray(mel[None, :, :]))
        result, = self.model.model.generate(inputs, [self.prompt], beam_size=1,
            suppress_tokens=self.suppressed_tokens, return_scores=True, return_no_speech_prob=True,
            max_length=160)
        if result.no_speech_prob > .7 or result.scores[0] < -1:
            return ""
        self.confidence = math.exp(result.scores[0])
        return self.tokenizer.decode(result.sequences_ids[0]).strip(" .!?")

    def wake(self, packet):
        if not packet.startswith("wav:"):
            return packet
        words = self.decode(io.BytesIO(base64.b64decode(packet[4:])))
        if re.match(r"^(?:hey[, ]+)?jarvis\b",words,re.I):
            return words
        # Windows heard a wake phrase, but Whisper couldn't verify the command.
        return "Jarvis"

    def listen(self, seconds=None, *, chime=False, on_phase=None, check_abort=None):
        np = self.np
        device = self.audio.query_devices(self.device, "input")
        rate = int(device["default_samplerate"])
        size = round(rate * FRAME_SECONDS)
        indices = np.arange(size)
        resample = np.arange(FRAME_SAMPLES) * size / FRAME_SAMPLES
        lead = deque(maxlen=10)
        frames = []
        silence = active = waited = 0
        timeout = (self.timeout if seconds is None else seconds) / FRAME_SECONDS
        h = np.zeros((1, 1, 128), dtype="float32")
        c = np.zeros_like(h)
        context = np.zeros(64, dtype="float32")
        self.confidence = None
        self.peak = 0.0
        with self.audio.InputStream(samplerate=rate,channels=1,dtype="float32",
                                    device=self.device,blocksize=size) as mic:
            if chime:
                import winsound
                winsound.Beep(700, 70)
            if on_phase:
                on_phase("listening")
            while True:
                block, _ = mic.read(size)
                block = block[:, 0]
                peak = float(np.max(np.abs(block)))
                self.peak = max(self.peak, peak)
                samples = np.interp(resample, indices, block).astype("float32") if size != FRAME_SAMPLES else block.copy()
                # Keep Silero's context across frames. Keep going after a PortAudio read overrun.
                adjusted = np.clip(samples * 4.0, -1.0, 1.0)
                clip = np.concatenate((context, adjusted))[None, :]
                prob, h, c = self.vad.run(None, {"input": clip, "h": h, "c": c})
                context = adjusted[-64:]
                voiced = prob.item() >= (.28 if frames else .42)
                if not frames:
                    lead.append(samples)
                    active = active + 1 if voiced else 0
                    if active >= 2:
                        frames.extend(lead)
                    else:
                        waited += 1
                        if waited >= timeout:
                            return ""
                    continue
                frames.append(samples)
                silence = 0 if voiced else silence + 1
                if silence * FRAME_SECONDS >= END_SILENCE or len(frames) * FRAME_SECONDS >= 15:
                    break
        if on_phase:
            on_phase("working")
        # Retain a short tail for quiet word endings while omitting the rest of the silence.
        samples = np.concatenate(frames[:len(frames) - max(0, silence - 5)])
        if check_abort and len(samples) <= 2 * SAMPLE_RATE:
            peak = np.max(np.abs(samples))
            if peak >= .001:
                normalized = samples * min(12.0, max(1.0, .35 / peak))
                wav = io.BytesIO()
                with wave.open(wav, "wb") as writer:
                    writer.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                    writer.writeframes((normalized * 32767).astype("<i2").tobytes())
                if check_abort(base64.b64encode(wav.getvalue()).decode("ascii")):
                    return "abort"
        return self.decode_samples(samples)
