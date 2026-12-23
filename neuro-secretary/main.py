"""
NeuroSecretary — главный файл запуска без веб-интерфейса.

Запуск (тестовый режим — программа сама спросит путь к записи):

    python main.py

Или из своего кода:

    from main import run_neurosecretary
    result = run_neurosecretary("встреча.mp4")

Конвейер: файл → ffmpeg (16 кГц моно) → faster-whisper (транскрипт с таймкодами)
→ GPT-1 аналитик (по частям, параллельно) → GPT-2 секретарь (протокол) → Word.
"""
from __future__ import annotations

import sys
from pathlib import Path

from core.config import DEFAULT_INPUT, DEFAULT_OUTPUT_DIR, PipelineConfig
from core.llm import fmt_ts
from core.pipeline import run
from core.pricing import fmt_money
from core.prompts import PROTOCOL_TEMPLATES


def load_settings(env_path: str | Path = Path(__file__).resolve().parent / ".env") -> bool:
    """Читает настройки (ключ OpenAI и др.) из файла .env. Возвращает True, если файл найден."""
    env_path = Path(env_path)
    if not env_path.exists():
        return False
    try:
        from dotenv import load_dotenv
    except ImportError:
        return False
    load_dotenv(env_path)
    return True


def print_progress(stage: str, percent: int, message: str, extra: dict | None = None) -> None:
    """Показывает ход обработки одной строкой в консоли."""
    sys.stdout.write(f"\r[{percent:3d}%] {message:<60}")
    sys.stdout.flush()


def print_summary(result: dict, preview_chars: int = 1500) -> None:
    """Понятный итог: время, стоимость, начало протокола и путь к Word-файлу."""
    t = result["timings"]
    print("\n")
    print("=" * 64)
    print("ГОТОВО")
    print("=" * 64)
    print(f"Длительность записи : {fmt_ts(result['duration'])}")
    print(f"Распознавание       : {result['engine']}")
    print(f"  время             : {t['asr']:.0f} с  (в {result['asr_speed']} раза быстрее записи)")
    if "analysis" in t:
        print(f"Анализ GPT-1 / GPT-2: {t['analysis']:.0f} с / {t['protocol']:.0f} с ({result['llm_model']})")
    print(f"Всего               : {t['total']:.0f} с")
    cost = result.get("cost")
    if cost:
        print(f"Стоимость           : {fmt_money(cost['total_usd'], cost['usd_rub'])}")
    if result["warning"]:
        print(f"Внимание            : {result['warning']}")
    print(f"Протокол в Word     : {result['docx_path']}")
    if result["protocol"]:
        print("\n----- Протокол (начало) -----")
        print(result["protocol"][:preview_chars])
        if len(result["protocol"]) > preview_chars:
            print("… (полностью — в Word-файле)")


def run_neurosecretary(input_path: str | Path = DEFAULT_INPUT,
                       output_dir: str | Path = DEFAULT_OUTPUT_DIR,
                       model: str = "small",
                       language: str = "ru",
                       template: str = "standard",
                       glossary: str = "",
                       title: str = "",
                       show_progress: bool = True) -> dict:
    """
    ГЛАВНАЯ ФУНКЦИЯ: обрабатывает запись встречи и возвращает результат.

    input_path  — аудио или видео (mp3, wav, m4a, ogg, flac, mp4, mov, mkv, webm…)
    output_dir  — куда сохранить Word-протокол
    model       — модель распознавания: small (быстро) | medium | large-v3-turbo (точно, лучше с GPU)
    language    — язык записи: ru | en | auto
    template    — формат протокола: standard | brief | project | lecture
    glossary    — имена участников и термины через запятую (подсказка для распознавания и GPT)
    title       — название встречи для заголовка протокола

    Возвращает словарь: segments (транскрипт), analysis (JSON аналитика), protocol (Markdown),
    docx_path, duration, timings, cost, warning.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Файл не найден: {input_path}")
    cfg = PipelineConfig().with_overrides(asr_model=model, asr_language=language, glossary=glossary)
    return run(input_path, Path(output_dir), cfg, template=template,
               title=title or input_path.stem,
               on_progress=print_progress if show_progress else None)


def ask(prompt: str, default: str = "") -> str:
    """input() с подсказкой значения по умолчанию (Enter — принять его)."""
    answer = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip().strip('"')
    return answer or default


def interactive_test() -> dict | None:
    """ТЕСТОВЫЙ ЗАПУСК: спрашивает файл и параметры, обрабатывает, печатает понятный итог."""
    print("=" * 64)
    print("NeuroSecretary — протокол встречи из аудио или видео")
    print("=" * 64)
    if not load_settings():
        print("Файл .env не найден: скопируйте .env.example в .env и впишите OPENAI_API_KEY.")
        print("Без ключа будет только транскрипт (без анализа и протокола).\n")

    path = ask("Путь к записи встречи", str(DEFAULT_INPUT))
    language = ask("Язык записи (ru / en / auto)", "ru")
    templates = ", ".join(PROTOCOL_TEMPLATES)
    template = ask(f"Формат протокола ({templates})", "standard")
    glossary = ask("Имена участников и термины через запятую (можно пропустить)", "")

    try:
        result = run_neurosecretary(path, language=language, template=template, glossary=glossary)
    except FileNotFoundError as exc:
        print(f"\n{exc}\nПроверьте путь (можно перетащить файл в окно консоли) и запустите снова.")
        return None
    print_summary(result)
    return result


if __name__ == "__main__":
    interactive_test()
