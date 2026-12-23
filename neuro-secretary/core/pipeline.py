"""Полный конвейер: файл → аудио → транскрипт → анализ → протокол → Word."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import asr, llm, pricing, report
from .audio import extract_audio
from .config import DEFAULT_INPUT, DEFAULT_OUTPUT_DIR, PipelineConfig

# on_progress(stage, percent 0..100, message, extra: dict | None)
ProgressFn = Optional[Callable[[str, int, str, Optional[dict]], None]]

STAGES = {
    "audio": (0, 5),
    "asr": (5, 80),
    "analysis": (80, 93),
    "protocol": (93, 98),
    "report": (98, 100),
}


def _pct(stage: str, frac: float) -> int:
    a, b = STAGES[stage]
    return int(a + (b - a) * max(0.0, min(1.0, frac)))


def run(src: str | Path = DEFAULT_INPUT, work_dir: str | Path = DEFAULT_OUTPUT_DIR,
        cfg: PipelineConfig | None = None, *,
        template: str = "standard", title: str = "", on_progress: ProgressFn = None) -> dict:
    cfg = cfg or PipelineConfig()
    src, work_dir = Path(src), Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}

    def report_progress(stage, frac, msg, extra=None):
        if on_progress:
            on_progress(stage, _pct(stage, frac), msg, extra)

    # 1. Аудио
    report_progress("audio", 0, "Извлекаем звуковую дорожку…")
    t = time.time()
    wav = extract_audio(src, work_dir)
    timings["audio"] = time.time() - t

    # 2. Распознавание
    report_progress("asr", 0, "Загружаем модель распознавания…")
    t = time.time()
    last = [0.0]

    def asr_progress(frac: float, segments: list):
        now = time.time()
        if now - last[0] > 2 or frac >= 1:  # не чаще раза в 2 секунды
            last[0] = now
            report_progress("asr", frac, f"Распознаём речь… {int(frac * 100)}%",
                            {"segments": segments})

    tr = asr.transcribe(wav, cfg, work_dir, asr_progress)
    timings["asr"] = time.time() - t
    segments, duration = tr["segments"], tr["duration"]
    report_progress("asr", 1, f"Распознано {len(segments)} фраз", {"segments": segments})

    result = {
        "segments": segments,
        "duration": duration,
        "language": tr.get("language"),
        "engine": tr["engine"],
        "llm_model": cfg.llm_model if cfg.openai_api_key else "—",
        "analysis": None,
        "protocol": "",
        "warning": "",
    }

    # 3–4. GPT-1 и GPT-2
    usage = pricing.Usage()
    if not segments:
        result["warning"] = "В записи не найдено речи."
    elif not cfg.openai_api_key:
        result["warning"] = "OPENAI_API_KEY не задан — сформирована только транскрипция."
    else:
        report_progress("analysis", 0, "GPT-1: анализируем встречу…")
        t = time.time()
        analysis = llm.analyze(
            segments, cfg,
            lambda f: report_progress("analysis", f, f"GPT-1: анализ частей… {int(f * 100)}%"),
            usage=usage,
        )
        timings["analysis"] = time.time() - t
        result["analysis"] = analysis

        report_progress("protocol", 0, "GPT-2: оформляем протокол…")
        t = time.time()
        result["protocol"] = llm.write_protocol(
            analysis, cfg, template, duration, datetime.now().strftime("%d.%m.%Y"), usage=usage)
        timings["protocol"] = time.time() - t

    # Стоимость: токены GPT (распознавание локальное — бесплатно)
    result["cost"] = pricing.summarize(usage, cfg.llm_model, duration)

    # 5. Word
    report_progress("report", 0, "Собираем Word-документ…")
    t = time.time()
    docx_path = work_dir / f"protocol_{datetime.now():%Y%m%d_%H%M%S}.docx"
    report.build_docx(docx_path, title=title or "Протокол совещания",
                      protocol_md=result["protocol"], analysis=result["analysis"],
                      segments=segments, meta=result)
    timings["report"] = time.time() - t

    # Временные аудиофайлы больше не нужны
    try:
        wav.unlink()
    except OSError:
        pass

    timings["total"] = sum(timings.values())
    result["timings"] = timings
    result["docx_path"] = str(docx_path)
    # Во сколько раз быстрее реального времени шло распознавание
    result["asr_speed"] = round(duration / timings["asr"], 1) if timings["asr"] else None
    report_progress("report", 1, "Готово")
    return result
