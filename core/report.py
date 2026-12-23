"""Экспорт результата: Word-документ и упрощённый Markdown → HTML для веб-интерфейса."""
from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from .config import DEFAULT_OUTPUT_DIR
from .llm import fmt_ts
from .pricing import fmt_money

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _add_runs(paragraph, text: str) -> None:
    """Добавляет текст с поддержкой **жирного**."""
    pos = 0
    for m in _BOLD.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos:m.start()])
        paragraph.add_run(m.group(1)).bold = True
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def _markdown_to_docx(doc: Document, md: str) -> None:
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith(">"):
            p = doc.add_paragraph()
            r = p.add_run(stripped.lstrip("> ").strip())
            r.italic = True
            r.font.color.rgb = RGBColor(0x9A, 0x6A, 0x00)
        elif stripped.startswith("### "):
            doc.add_heading(stripped[4:].strip(), level=3)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:].strip(), level=2)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:].strip(), level=1)
        elif re.match(r"^[-*•]\s+", stripped):
            style = "List Bullet 2" if indent >= 2 else "List Bullet"
            _add_runs(doc.add_paragraph(style=style), re.sub(r"^[-*•]\s+", "", stripped))
        elif re.match(r"^\d+[.)]\s+", stripped):
            _add_runs(doc.add_paragraph(style="List Number"), re.sub(r"^\d+[.)]\s+", "", stripped))
        else:
            _add_runs(doc.add_paragraph(), stripped)


def _tasks_table(doc: Document, tasks: list) -> None:
    rows = [t for t in tasks if isinstance(t, dict) and t.get("task")]
    if not rows:
        return
    doc.add_heading("Сводная таблица задач", level=2)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, title in zip(table.rows[0].cells, ["№", "Задача", "Ответственный", "Срок"]):
        cell.text = title
    for i, t in enumerate(rows, 1):
        cells = table.add_row().cells
        cells[0].text = str(i)
        cells[1].text = str(t.get("task", ""))
        cells[2].text = str(t.get("owner") or "не указано")
        cells[3].text = str(t.get("deadline") or "не указано")


def build_docx(path: Path = DEFAULT_OUTPUT_DIR / "protocol.docx", *, title: str, protocol_md: str,
               analysis: dict | None,
               segments: list[dict], meta: dict) -> Path:
    path = Path(path)
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading(title or "Протокол совещания", 0)
    info = doc.add_paragraph()
    info.add_run(
        f"Сформировано NeuroSecretary · {datetime.now():%d.%m.%Y %H:%M}\n"
        f"Длительность записи: {fmt_ts(meta.get('duration', 0))} · "
        f"Распознавание: {meta.get('engine', '—')} · Модель анализа: {meta.get('llm_model', '—')}"
        + (f"\nСтоимость обработки: {fmt_money(meta['cost']['total_usd'], meta['cost']['usd_rub'])} "
           f"(токены: {meta['cost']['tokens_in']:,} вход / {meta['cost']['tokens_out']:,} выход)".replace(",", " ")
           if meta.get("cost") else "")
    ).font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    if protocol_md:
        _markdown_to_docx(doc, protocol_md)
    else:
        doc.add_paragraph("Протокол не сформирован (не задан OPENAI_API_KEY). Ниже — транскрипция.")

    if analysis:
        _tasks_table(doc, analysis.get("tasks") or [])

    doc.add_page_break()
    doc.add_heading("Приложение. Транскрипция с таймкодами", level=1)
    for s in segments:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        r = p.add_run(f"[{fmt_ts(s['start'])}] ")
        r.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
        p.add_run(s["text"])

    foot = doc.add_paragraph("Документ сгенерирован автоматически и требует проверки ответственным лицом.")
    foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    foot.runs[0].font.size = Pt(8)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


def markdown_to_html(md: str) -> str:
    """Минимальный безопасный рендер Markdown (заголовки, списки, жирный) для веб-страницы."""
    out, in_list = [], False
    for raw in (md or "").splitlines():
        line = raw.strip()
        esc = _BOLD.sub(r"<strong>\1</strong>", html.escape(line))
        m_head = re.match(r"^(#{1,3})\s+(.*)$", line)
        m_item = re.match(r"^(?:[-*•]|\d+[.)])\s+(.*)$", line)
        if m_item:
            if not in_list:
                out.append("<ul>")
                in_list = True
            item = _BOLD.sub(r"<strong>\1</strong>", html.escape(m_item.group(1)))
            out.append(f"<li>{item}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith(">"):
            note = _BOLD.sub(r"<strong>\1</strong>", html.escape(line.lstrip("> ").strip()))
            out.append(f'<p class="note">{note}</p>')
        elif m_head:
            level = len(m_head.group(1)) + 1  # # → h2, ## → h3
            text = _BOLD.sub(r"<strong>\1</strong>", html.escape(m_head.group(2)))
            out.append(f"<h{level}>{text}</h{level}>")
        elif line:
            out.append(f"<p>{esc}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)
