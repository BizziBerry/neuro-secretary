"""
Подготовка аудио.

Главное ускорение по сравнению с прототипом: вместо стерео 44.1 кГц mp3 (192 кбит/с)
сразу извлекаем то, что реально нужно Whisper, — моно 16 кГц. Файл меньше в разы,
декодирование быстрее, и не нужны три запасных метода через pydub.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .config import DEFAULT_INPUT, DEFAULT_OUTPUT_DIR

VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".opus"}
SUPPORTED_EXT = VIDEO_EXT | AUDIO_EXT


class AudioError(RuntimeError):
    pass


def check_ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise AudioError(
            "Не найден ffmpeg/ffprobe. Установите ffmpeg и добавьте его в PATH "
            "(Windows: winget install ffmpeg; macOS: brew install ffmpeg; Linux: apt install ffmpeg)."
        )


def get_duration(path: str | Path = DEFAULT_INPUT) -> float:
    """Длительность медиафайла в секундах (через ffprobe)."""
    check_ffmpeg()
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise AudioError(f"ffprobe не смог прочитать файл: {res.stderr.strip()[:300]}")
    try:
        return float(json.loads(res.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return 0.0


def extract_audio(src: str | Path = DEFAULT_INPUT, dst_dir: str | Path = DEFAULT_OUTPUT_DIR) -> Path:
    """
    Извлекает звуковую дорожку в WAV 16 кГц моно.
    Работает одинаково для видео и аудио. Без таймаута — длинные записи не обрываются.
    """
    check_ffmpeg()
    src = Path(src)
    Path(dst_dir).mkdir(parents=True, exist_ok=True)
    dst = Path(dst_dir) / f"{src.stem}_16k.wav"
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-vn",            # без видео
        "-ac", "1",       # моно
        "-ar", "16000",   # 16 кГц — родная частота Whisper
        "-c:a", "pcm_s16le",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not dst.exists() or dst.stat().st_size < 1024:
        raise AudioError(f"Не удалось извлечь аудио: {res.stderr.strip()[:500] or 'пустой результат'}")
    return dst


def load_wav(path: str | Path = DEFAULT_OUTPUT_DIR / "sample_16k.wav"):
    """
    Читает WAV 16 кГц моно (из extract_audio) в numpy float32.
    Модели передаётся готовый массив, поэтому faster-whisper не обращается к PyAV —
    это обходит несовместимость версий PyAV (ошибка «unexpected keyword argument
    'metadata_errors'») и экономит повторное декодирование.
    """
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise AudioError("Ожидался WAV 16 бит моно")
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
