"""
Распознавание речи (ASR) — локально, на faster-whisper (CTranslate2).

Та же модель Whisper, но в несколько раз быстрее openai-whisper при той же точности,
на CPU работает в int8. Дополнительно:
  - beam_size=1 (жадный поиск) вместо beam 5 / best_of 5 в прототипе;
  - VAD-фильтр выкидывает тишину, она не распознаётся вообще;
  - батчевый режим (BatchedInferencePipeline) обрабатывает несколько фрагментов параллельно;
  - модель загружается один раз и переиспользуется;
  - при неподходящей видеокарте автоматически выбирается другой режим или CPU.
Записи никуда не отправляются — распознавание полностью на своём компьютере.
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Callable, Optional

from .audio import load_wav
from .config import DEFAULT_OUTPUT_DIR, PipelineConfig

# На Windows без режима разработчика huggingface_hub пишет длинное (безвредное) предупреждение
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

log = logging.getLogger(__name__)

Segment = dict  # {"start": float, "end": float, "text": str}
ProgressCb = Optional[Callable[[float, list], None]]

_model_cache: dict = {}
_model_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Локальный движок: faster-whisper
# ---------------------------------------------------------------------------
def _resolve_device(cfg: PipelineConfig) -> tuple[str, str]:
    device = cfg.asr_device
    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    compute = cfg.asr_compute_type
    if compute == "auto":
        compute = "float16" if device == "cuda" else "int8"
    return device, compute


def _candidates(cfg: PipelineConfig) -> list[tuple[str, str]]:
    """
    Варианты (устройство, точность) в порядке предпочтения.
    Не все видеокарты умеют float16 (например, старые и мобильные GeForce),
    а без CUDA/cuDNN GPU не работает вовсе — поэтому всегда есть запасной вариант CPU int8.
    """
    device, compute = _resolve_device(cfg)
    out = [(device, compute)]
    if device == "cuda" and cfg.asr_compute_type == "auto":
        out += [("cuda", "int8_float16"), ("cuda", "int8"), ("cuda", "float32")]
    out.append(("cpu", "int8"))
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def _load(cfg: PipelineConfig, device: str, compute: str):
    from faster_whisper import WhisperModel

    key = (cfg.asr_model, device, compute)
    with _model_lock:
        if key not in _model_cache:
            kwargs = dict(device=device, compute_type=compute)
            if cfg.asr_cpu_threads and device == "cpu":
                kwargs["cpu_threads"] = cfg.asr_cpu_threads
            if cfg.asr_models_dir:
                kwargs["download_root"] = cfg.asr_models_dir
            _model_cache[key] = WhisperModel(cfg.asr_model, **kwargs)
        return _model_cache[key]


def get_local_model(cfg: PipelineConfig):
    """Загружает модель один раз на процесс; если устройство не подходит — пробует следующее."""
    errors = []
    for device, compute in _candidates(cfg):
        try:
            return _load(cfg, device, compute), device, compute
        except Exception as exc:  # ValueError про float16, RuntimeError про CUDA и т.п.
            errors.append(f"{device}/{compute}: {exc}")
            log.warning("Не удалось загрузить Whisper на %s/%s: %s", device, compute, exc)
    raise RuntimeError("Не удалось загрузить модель Whisper:\n" + "\n".join(errors))


def transcribe_local(wav: Path, cfg: PipelineConfig, progress: ProgressCb = None) -> dict:
    try:
        return _transcribe_local(wav, cfg, progress)
    except Exception as exc:
        # Модель загрузилась на GPU, но при распознавании не хватило библиотек CUDA/cuDNN
        # или видеопамяти — повторяем на процессоре.
        msg = str(exc).lower()
        gpu_error = any(w in msg for w in ("cuda", "cudnn", "cublas", "gpu"))
        if cfg.asr_device == "cpu" or not gpu_error:
            raise
        log.warning("Ошибка GPU при распознавании (%s), повторяем на CPU", exc)
        with _model_lock:
            for key in [k for k in _model_cache if k[1] == "cuda"]:
                del _model_cache[key]
        return _transcribe_local(wav, cfg.with_overrides(asr_device="cpu", asr_compute_type="int8"), progress)


def _transcribe_local(wav: Path, cfg: PipelineConfig, progress: ProgressCb = None) -> dict:
    model, device, compute = get_local_model(cfg)
    # auto / пусто — Whisper сам определяет язык по первым 30 секундам
    language = None if cfg.asr_language in ("", "auto") else cfg.asr_language

    common = dict(
        language=language,
        beam_size=max(1, cfg.asr_beam_size),
        condition_on_previous_text=False,  # меньше «зацикливаний» на длинных записях
    )
    if cfg.glossary.strip():
        # hotwords подмешиваются в подсказку КАЖДОГО окна (initial_prompt — только первого)
        common["hotwords"] = " ".join(cfg.glossary.split())[:400]

    audio = load_wav(wav)  # массив 16 кГц — PyAV не нужен
    seg_iter = None
    if cfg.asr_batch_size and cfg.asr_batch_size > 1:
        try:
            from faster_whisper import BatchedInferencePipeline
            pipe = BatchedInferencePipeline(model=model)
            seg_iter, info = pipe.transcribe(audio, batch_size=cfg.asr_batch_size, **common)
        except (ImportError, TypeError) as exc:  # старая версия faster-whisper
            log.warning("Батчевый режим недоступен (%s), работаем без него", exc)
            seg_iter = None
    if seg_iter is None:
        seg_iter, info = model.transcribe(
            audio, vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500), **common,
        )

    duration = float(getattr(info, "duration", 0) or 0) or len(audio) / 16000
    segments: list[Segment] = []
    # faster-whisper возвращает генератор: распознавание идёт по мере чтения,
    # поэтому прогресс и «живой» транскрипт доступны сразу.
    for s in seg_iter:
        text = s.text.strip()
        if text:
            segments.append({"start": float(s.start), "end": float(s.end), "text": text})
        if progress and duration:
            progress(min(1.0, s.end / duration), segments)

    return {
        "segments": segments,
        "duration": duration,
        "language": getattr(info, "language", language) or language,
        "engine": f"faster-whisper {cfg.asr_model} ({device}, {compute})",
    }


def transcribe(wav: Path, cfg: PipelineConfig, work_dir: Path = DEFAULT_OUTPUT_DIR,
               progress: ProgressCb = None) -> dict:
    return transcribe_local(wav, cfg, progress)
