"""
Фоновая обработка встреч.

Для учебного демо используется очередь в отдельном фоновом потоке (один рабочий): страница не «висит», пока распознаётся час записи, а модель Whisper
грузится в память один раз. Для продакшена этот модуль заменяется на Celery/RQ —
интерфейс (submit) остаётся тем же.
"""
from __future__ import annotations

import logging
import queue
import threading
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from core import pipeline
from core.config import PipelineConfig

from .models import Meeting

log = logging.getLogger(__name__)

_queue: "queue.Queue[int]" = queue.Queue()
_active: set[int] = set()
_active_lock = threading.Lock()
_worker: threading.Thread | None = None


def _worker_loop() -> None:
    while True:
        _process(_queue.get())


def _ensure_worker() -> None:
    # Поток-демон: Ctrl+C останавливает сервер сразу, не дожидаясь конца распознавания
    global _worker
    with _active_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_worker_loop, name="neurosecretary", daemon=True)
            _worker.start()


def active_ids() -> set[int]:
    with _active_lock:
        return set(_active)


def submit(meeting_id: int) -> None:
    with _active_lock:
        _active.add(meeting_id)
    _ensure_worker()
    _queue.put(meeting_id)


def recover_stale() -> None:
    """Задачи, которые «висят» после перезапуска сервера, помечаем как ошибочные."""
    Meeting.objects.filter(
        status__in=[Meeting.Status.QUEUED, Meeting.Status.PROCESSING]
    ).exclude(pk__in=active_ids()).update(
        status=Meeting.Status.ERROR,
        error="Обработка прервана перезапуском сервера. Загрузите файл ещё раз.",
    )


def _update(meeting_id: int, **fields) -> None:
    Meeting.objects.filter(pk=meeting_id).update(**fields)


def _process(meeting_id: int) -> None:
    close_old_connections()
    try:
        m = Meeting.objects.get(pk=meeting_id)
        _update(meeting_id, status=Meeting.Status.PROCESSING, started_at=timezone.now(),
                progress=0, message="Подготовка…")

        cfg = PipelineConfig().with_overrides(asr_model=m.asr_model, glossary=m.glossary,
                                              asr_language=m.language, protocol_language=m.protocol_language)
        rel_dir = Path("results") / str(m.pk)
        work_dir = Path(settings.MEDIA_ROOT) / rel_dir

        def on_progress(stage, pct, msg, extra):
            fields = dict(stage=stage, progress=pct, message=msg[:255])
            if extra and "segments" in extra:
                fields["segments"] = list(extra["segments"])
            _update(meeting_id, **fields)

        res = pipeline.run(m.file.path, work_dir, cfg, template=m.template,
                           title=m.display_title, on_progress=on_progress)

        _update(
            meeting_id,
            status=Meeting.Status.DONE,
            progress=100,
            stage="done",
            message="Готово",
            duration=res["duration"],
            engine_info=res["engine"],
            segments=res["segments"],
            analysis=res["analysis"],
            protocol=res["protocol"],
            docx=(rel_dir / Path(res["docx_path"]).name).as_posix(),
            timings={**res["timings"], "asr_speed": res["asr_speed"], "llm_model": res["llm_model"],
                     "cost": res.get("cost")},
            warning=res["warning"],
            finished_at=timezone.now(),
        )

        if settings.DELETE_SOURCE_AFTER_PROCESSING and m.file:
            m.file.delete(save=False)
            _update(meeting_id, file="")
    except Exception as exc:  # показываем пользователю понятную ошибку, а не падаем молча
        log.exception("Ошибка обработки встречи %s", meeting_id)
        _update(meeting_id, status=Meeting.Status.ERROR, error=f"{type(exc).__name__}: {exc}"[:2000],
                finished_at=timezone.now())
    finally:
        with _active_lock:
            _active.discard(meeting_id)
        close_old_connections()
