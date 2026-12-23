"""
Запуск без веб-интерфейса и замер скорости.

    python -m core.cli встреча.mp4
    python -m core.cli встреча.mp4 --model medium --template brief
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import PipelineConfig
from .llm import fmt_ts
from .pipeline import run
from .pricing import fmt_money


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    ap = argparse.ArgumentParser(description="NeuroSecretary: протокол встречи из аудио/видео")
    ap.add_argument("file")
    ap.add_argument("--out", default="output", help="папка для результатов")
    ap.add_argument("--model", help="small | medium | large-v3-turbo …")
    ap.add_argument("--template", default="standard", help="standard | brief | project")
    ap.add_argument("--title", default="")
    ap.add_argument("--glossary", default="", help="имена и термины через запятую")
    ap.add_argument("--lang", choices=["ru", "en", "auto"], help="язык записи")
    ap.add_argument("--protocol-lang", choices=["ru", "en"], help="язык протокола")
    args = ap.parse_args()

    cfg = PipelineConfig().with_overrides(asr_model=args.model, glossary=args.glossary,
                                          asr_language=args.lang, protocol_language=args.protocol_lang)

    def progress(stage, pct, msg, extra):
        sys.stdout.write(f"\r[{pct:3d}%] {msg:<60}")
        sys.stdout.flush()

    res = run(args.file, Path(args.out), cfg, template=args.template, title=args.title,
              on_progress=progress)
    t = res["timings"]
    print("\n")
    print(f"Длительность записи : {fmt_ts(res['duration'])}")
    print(f"Распознавание       : {res['engine']}")
    print(f"  время ASR         : {t['asr']:.1f} с  (×{res['asr_speed']} быстрее реального времени)")
    if "analysis" in t:
        print(f"  GPT-1 / GPT-2     : {t['analysis']:.1f} с / {t['protocol']:.1f} с")
    print(f"Итого               : {t['total']:.1f} с")
    c = res.get("cost")
    if c:
        print(f"Токены GPT          : {c['tokens_in']} вход / {c['tokens_out']} выход")
        for name, st in c["stages"].items():
            label = "GPT-1 аналитик" if name == "analysis" else "GPT-2 секретарь"
            print(f"  {label:<17} : {st['calls']} запр., {st['input']}/{st['output']} ток., {fmt_money(st['usd'])}")
        print(f"Распознавание       : {fmt_money(c['asr_usd'])} ({c['asr_note']})")
        print(f"Стоимость итого     : {fmt_money(c['total_usd'], c['usd_rub'])}")
        if c["per_hour_usd"] is not None:
            print(f"  в пересчёте на час: {fmt_money(c['per_hour_usd'], c['usd_rub'])}")
    if res["warning"]:
        print(f"⚠ {res['warning']}")
    print(f"Word                : {res['docx_path']}")


if __name__ == "__main__":
    main()
