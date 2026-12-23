"""
Двухэтапный анализ GPT, переработанный под длинные записи.

В прототипе в GPT-1 уходило только full_text[:8000] — это первые ~10 минут речи,
остальная часть встречи терялась. Теперь:

  1. Транскрипт с таймкодами режется на части по ~12 000 символов по границам реплик.
  2. GPT-1 (аналитик) обрабатывает части ПАРАЛЛЕЛЬНО и возвращает JSON.
  3. Результаты склеиваются в Python (без лишнего запроса к модели).
  4. GPT-2 (секретарь) оформляет протокол по выбранному шаблону.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from .config import PipelineConfig
from .prompts import (ANALYST_SYSTEM, ANALYST_USER, LANG_NAMES, PROTOCOL_TEMPLATES,
                      SECRETARY_SYSTEM, SECRETARY_USER)

LIST_KEYS = ["participants", "agenda", "discussion", "decisions", "tasks",
             "agreements", "risks", "kpi", "open_questions"]


def fmt_ts(seconds: float) -> str:
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def segments_to_lines(segments: list[dict]) -> list[str]:
    return [f"[{fmt_ts(s['start'])}] {s['text']}" for s in segments if s.get("text")]


def chunk_lines(lines: list[str], max_chars: int) -> list[list[str]]:
    """Режет список реплик на части не длиннее max_chars, не разрывая реплики."""
    chunks, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) + 1 > max_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append(cur)
    return chunks


def _glossary_block(cfg: PipelineConfig) -> str:
    g = " ".join(cfg.glossary.split())
    if not g:
        return ""
    return ("\nПравильное написание имён и терминов (распознавание могло их исказить — "
            f"исправляй похожие варианты на эти): {g}\n")


def _client(cfg: PipelineConfig):
    from openai import OpenAI
    kwargs = {"api_key": cfg.openai_api_key}
    if cfg.openai_base_url:
        kwargs["base_url"] = cfg.openai_base_url
    return OpenAI(**kwargs)


def _parse_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {}


def _norm(value) -> str:
    if isinstance(value, dict):
        value = value.get("text") or value.get("task") or value.get("name") or value.get("metric") \
            or json.dumps(value, ensure_ascii=False)
    return re.sub(r"\W+", " ", str(value)).strip().lower()


def merge_analyses(parts: list[dict]) -> dict:
    """Склеивает JSON-ответы аналитика по частям, убирая точные дубли."""
    merged: dict = {"topics": [], "meeting_date": ""}
    for key in LIST_KEYS:
        merged[key] = []
    seen = {key: set() for key in LIST_KEYS}
    # Тип записи — по большинству частей
    types = [str(p.get("recording_type", "")).strip().lower() for p in parts if p.get("recording_type")]
    if types:
        merged["recording_type"] = max(set(types), key=types.count)
    counts = [int(m) for p in parts for m in re.findall(r"\d+", str(p.get("speakers_count", "")))[:1]]
    if counts:
        merged["speakers_count"] = max(counts)
    for p in parts:
        if not merged["meeting_date"] and isinstance(p.get("meeting_date"), str):
            merged["meeting_date"] = p["meeting_date"].strip()
        t = p.get("topic")
        if isinstance(t, str) and t.strip() and t.strip() not in merged["topics"]:
            merged["topics"].append(t.strip())
        for key in LIST_KEYS:
            for item in p.get(key) or []:
                n = _norm(item)
                if n and n not in seen[key]:
                    seen[key].add(n)
                    merged[key].append(item)
    return merged


def analyze(segments: list[dict], cfg: PipelineConfig,
            progress: Optional[Callable[[float], None]] = None, usage=None) -> dict:
    """GPT-1: параллельный анализ всех частей транскрипта."""
    client = _client(cfg)
    chunks = chunk_lines(segments_to_lines(segments), cfg.llm_chunk_chars)
    if not chunks:
        return merge_analyses([])
    done = [0]

    def work(i: int, lines: list[str]) -> dict:
        span = f"{lines[0][1:].split(']')[0]}–{lines[-1][1:].split(']')[0]}"
        resp = client.chat.completions.create(
            model=cfg.llm_model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": ANALYST_SYSTEM},
                {"role": "user", "content": ANALYST_USER.format(
                    part=i + 1, total=len(chunks), span=span, text="\n".join(lines),
                    glossary=_glossary_block(cfg),
                    lang=LANG_NAMES.get(cfg.protocol_language, "русском"))},
            ],
        )
        if usage is not None:
            usage.add("analysis", resp)
        result = _parse_json(resp.choices[0].message.content or "")
        done[0] += 1
        if progress:
            progress(done[0] / len(chunks))
        return result

    with ThreadPoolExecutor(max_workers=max(1, cfg.llm_parallel)) as ex:
        results = list(ex.map(lambda a: work(*a), enumerate(chunks)))
    merged = merge_analyses(results)
    merged["_chunks"] = len(chunks)
    return merged


def write_protocol(analysis: dict, cfg: PipelineConfig, template_key: str,
                   duration: float, upload_date: str, usage=None) -> str:
    """GPT-2: оформление протокола по шаблону."""
    client = _client(cfg)
    template = PROTOCOL_TEMPLATES.get(template_key, PROTOCOL_TEMPLATES["standard"])["template"]
    data = {k: v for k, v in analysis.items() if not k.startswith("_")}
    resp = client.chat.completions.create(
        model=cfg.llm_model,
        temperature=cfg.llm_temperature,
        messages=[
            {"role": "system", "content": SECRETARY_SYSTEM},
            {"role": "user", "content": SECRETARY_USER.format(
                template=template,
                duration=fmt_ts(duration),
                upload_date=upload_date,
                analysis=json.dumps(data, ensure_ascii=False, indent=1),
                glossary=_glossary_block(cfg),
                lang=LANG_NAMES.get(cfg.protocol_language, "русском"),
            )},
        ],
    )
    if usage is not None:
        usage.add("protocol", resp)
    return tidy_protocol((resp.choices[0].message.content or "").strip(),
                         analysis.get("recording_type", ""), cfg.protocol_language)


_EMPTY = re.compile(r"^(не\s+(указано|зафиксировано|обсуждал\w*|выявлено|определено)|нет|отсутству\w*|—|-|"
                    r"not\s+(specified|mentioned|recorded|discussed|identified)|none|n/?a)\.?$", re.I)
_TYPE_NAMES = {"лекция": "лекцию", "интервью": "интервью", "выступление": "выступление"}


def tidy_protocol(md: str, recording_type: str = "", lang: str = "ru") -> str:
    """
    Приводит ответ GPT-2 к аккуратному виду (детерминированно, не полагаясь на модель):
      - разделы, где только «не указано / не зафиксировано», убираются и
        перечисляются одной строкой в конце;
      - плашка о типе записи формулируется единообразно.
    """
    # плашку о типе записи и строку «Не зафиксировано» ставим сами — убираем авторские версии модели
    lines = [l for l in md.splitlines()
             if not l.lstrip().startswith(">")
             and not re.match(r"^\W*(не\s+зафиксировано|not\s+recorded)\W*:", l.strip(), re.I)]
    out, empty, i = [], [], 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("#"):
                j += 1
            body = [re.sub(r"^[-*•]\s*|\d+[.)]\s*", "", b.strip()).strip("* ") for b in lines[i + 1:j]]
            body = [b for b in body if b]
            if not body or all(_EMPTY.match(b) for b in body):
                title = re.sub(r"^\d+[.)]?\s*", "", line[3:]).split("(")[0].strip(" :")
                empty.append(title.lower())
                i = j
                continue
            out.extend(lines[i:j])
            i = j
            continue
        out.append(line)
        i += 1

    # Перенумеровываем разделы «## N. …» после удаления пустых
    n = 0
    for k, l in enumerate(out):
        if re.match(r"^##\s+\d+[.)]\s*", l):
            n += 1
            out[k] = re.sub(r"^##\s+\d+[.)]\s*", f"## {n}. ", l)
        elif re.match(r"^\s*[-*•]\s+[^:]{1,40}:\s*$", l):  # «- Дата и время:» без значения
            out[k] = l.rstrip() + (" not specified" if lang == "en" else " не указано")

    text = "\n".join(out).strip()
    if empty:
        label = "Not recorded" if lang == "en" else "Не зафиксировано"
        text += f"\n\n**{label}:** " + ", ".join(empty) + "."
    rt = (recording_type or "").strip().lower()
    if lang == "en":
        if rt and rt not in ("совещание", "meeting"):
            text = "> This recording does not look like a meeting: decisions and tasks may be absent.\n\n" + text
        return text
    if rt and rt not in ("совещание", "meeting"):
        what = _TYPE_NAMES.get(rt, "")
        note = (f"> Запись похожа на {what}, а не на совещание: решений и задач в ней может не быть."
                if what else "> Запись не похожа на совещание: решений и задач в ней может не быть.")
        text = note + "\n\n" + text
    return text
