import json
import math
import os
import subprocess
import sys
from functools import cached_property
from typing import NamedTuple
from pathlib import Path

import ctranslate2
import numpy as np
import sentencepiece
import torch
from faster_whisper import WhisperModel

RATE = 24000
MAX_SECONDS = 180
FORMATS = {"mp4": "mov", "m4a": "mov", "mov": "mov", "webm": "matroska", "mkv": "matroska", "mp3": "mp3", "wav": "wav"}
MODELS = Path(os.environ.get("DUB_MODELS", Path(__file__).parent / "models"))
THREADS = 2


class Cue(NamedTuple):
    start: float
    text: str


def read_captions(source):
    try:
        payload = json.loads(source.read_text())
        duration = payload["duration"]
        rows = payload["cues"]
        if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS:
            raise ValueError
        if not isinstance(rows, list) or not 1 <= len(rows) <= 120:
            raise ValueError
        cues = []
        previous = -1
        for row in rows:
            start, text = row["start"], row["text"]
            if (type(start) not in (int, float) or not 0 <= start < duration or start <= previous
                    or not isinstance(text, str) or not 1 <= len(text.strip()) <= 500):
                raise ValueError
            cues.append(Cue(start, text.strip()))
            previous = start
        return cues, duration
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        raise ValueError("Некорректные данные расшифровки.") from None


class Dubbing:
    @cached_property
    def whisper(self):
        return WhisperModel("tiny.en", device="cpu", compute_type="int8",
                            cpu_threads=THREADS, download_root=str(MODELS / "whisper"),
                            local_files_only=True)

    @cached_property
    def translation(self):
        root = MODELS / "translate-en_ru-1_9"
        tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(root / "sentencepiece.model"))
        model = ctranslate2.Translator(str(root / "model"), device="cpu", compute_type="int8",
                                      inter_threads=1, intra_threads=THREADS)
        return tokenizer, model

    @cached_property
    def speech(self):
        torch.set_num_threads(THREADS)
        model = torch.package.PackageImporter(str(MODELS / "silero.pt")).load_pickle("tts_models", "model")
        model.to("cpu")
        return model

    def render(self, source, kind, output, voice):
        if kind == 'captions':
            cues, duration = read_captions(source)
            return self.render_track(cues, round(duration * RATE), output, voice)
        audio = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2",
             "-protocol_whitelist", "file,pipe", "-f", FORMATS[kind], "-i", str(source),
             "-t", str(MAX_SECONDS + 1), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60
        ).stdout
        samples = np.frombuffer(audio, dtype="<f4")
        if not len(samples) or len(samples) > MAX_SECONDS * 16000:
            raise ValueError(f"Нужна аудиодорожка длительностью до {MAX_SECONDS} секунд.")

        segments, _ = self.whisper.transcribe(samples, language="en", beam_size=3)
        segments = [segment for segment in segments if segment.text.strip()]
        if not segments:
            raise ValueError("Разборчивая английская речь не найдена.")

        return self.render_track(segments, round(len(samples) * RATE / 16000), output, voice)

    def render_track(self, segments, frames, output, voice):
        tokenizer, translator = self.translation
        tokens = [tokenizer.encode(item.text.strip(), out_type=str) for item in segments]
        translations = translator.translate_batch(tokens, beam_size=3, max_decoding_length=256)
        track = np.zeros(frames, dtype=np.float32)
        transcript = []
        for index, (segment, translation) in enumerate(zip(segments, translations)):
            text = tokenizer.decode(translation.hypotheses[0]).strip()
            if not text:
                continue
            waveform = self.speech.apply_tts(text=text, speaker=voice, sample_rate=RATE,
                                            put_accent=True, put_yo=True).numpy()
            start = round(segment.start * RATE)
            next_start = segments[index + 1].start if index + 1 < len(segments) else len(track) / RATE
            end = min(len(track), round(next_start * RATE))
            if end <= start:
                continue
            if len(waveform) > end - start:
                factor = len(waveform) / (end - start)
                waveform = np.frombuffer(subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(RATE),
                     "-i", "pipe:0", "-af", f"atempo={min(factor, 2):.5f}", "-f", "f32le", "pipe:1"],
                    input=waveform.astype("<f4").tobytes(), check=True, capture_output=True, timeout=10
                ).stdout, dtype="<f4")
            waveform = waveform[:end - start].copy()
            fade = min(RATE // 100, len(waveform))
            if fade:
                waveform[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            track[start:start + len(waveform)] = waveform
            transcript.append({"start": segment.start, "english": segment.text.strip(), "russian": text})

        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE),
                        "-ac", "1", "-i", "pipe:0", "-codec:a", "libmp3lame", "-b:a", "80k", str(output)],
                       input=track.astype("<f4").tobytes(), check=True, capture_output=True, timeout=30)
        return transcript

if __name__ == "__main__":
    source, kind, output, voice = sys.argv[1:]
    try:
        transcript = Dubbing().render(Path(source), kind, Path(output), voice)
        print(json.dumps({"status": "ready", "transcript": transcript}, ensure_ascii=False))
    except ValueError as error:
        print(json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False))
