"""Настройки конвейера. Читаются из переменных окружения (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


# Пресеты качества для локального распознавания.
# Чем крупнее модель — тем точнее, но медленнее.
ASR_PRESETS = {
    "fast": "small",               # быстрый вариант для CPU
    "balanced": "medium",          # компромисс
    "accurate": "large-v3-turbo",  # лучший вариант при наличии GPU
}


# Пути по умолчанию: функции, которые читают и сохраняют файлы, можно вызвать без аргументов
PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = PROJECT_DIR / "samples" / "sample.m4a"   # положите сюда любую запись встречи
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "output"


@dataclass
class PipelineConfig:
    # --- Распознавание речи (локально, faster-whisper) ---
    asr_model: str = field(default_factory=lambda: _env("ASR_MODEL", "small"))
    asr_device: str = field(default_factory=lambda: _env("ASR_DEVICE", "auto"))        # auto | cpu | cuda
    asr_compute_type: str = field(default_factory=lambda: _env("ASR_COMPUTE_TYPE", "auto"))  # auto | int8 | float16
    asr_language: str = field(default_factory=lambda: _env("ASR_LANGUAGE", "ru"))      # ru | en | auto
    asr_beam_size: int = field(default_factory=lambda: _env_int("ASR_BEAM_SIZE", 1))
    asr_batch_size: int = field(default_factory=lambda: _env_int("ASR_BATCH_SIZE", 8))  # 0 — без батчинга
    asr_cpu_threads: int = field(default_factory=lambda: _env_int("ASR_CPU_THREADS", 0))  # 0 — все ядра
    asr_models_dir: str = field(default_factory=lambda: _env("ASR_MODELS_DIR", ""))
    # Имена участников и термины — подсказка для Whisper и образец написания для GPT
    glossary: str = ""

    # --- LLM ---
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL"))  # для прокси/совместимых API
    llm_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", "gpt-4o-mini"))
    llm_temperature: float = 0.2
    # Язык протокола: ru | en (запись на английском можно сразу получить с русским протоколом)
    protocol_language: str = field(default_factory=lambda: _env("PROTOCOL_LANGUAGE", "ru"))
    # Размер одной части транскрипта для GPT-1 (символов). Длинная встреча режется на части,
    # каждая анализируется параллельно — ничего не теряется (в прототипе было [:8000]).
    llm_chunk_chars: int = field(default_factory=lambda: _env_int("LLM_CHUNK_CHARS", 12000))
    llm_parallel: int = field(default_factory=lambda: _env_int("LLM_PARALLEL", 4))

    def with_overrides(self, **kwargs) -> "PipelineConfig":
        data = {**self.__dict__}
        data.update({k: v for k, v in kwargs.items() if v not in (None, "")})
        return PipelineConfig(**data)
