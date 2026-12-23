import re
from pathlib import Path
from urllib.parse import quote

from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.llm import fmt_ts, segments_to_lines
from core.pricing import fmt_money
from core.prompts import PROTOCOL_TEMPLATES
from core.report import markdown_to_html

from . import tasks
from .forms import QUALITY_MAP, UploadForm
from .models import Meeting


def _is_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def index(request):
    tasks.recover_stale()
    if request.method == "POST":
        form = UploadForm(request.POST, request.FILES)
        if form.is_valid():
            f = form.cleaned_data["file"]
            engine, model = QUALITY_MAP[form.cleaned_data["quality"]]
            m = Meeting.objects.create(
                title=form.cleaned_data["title"],
                original_name=f.name,
                file=f,
                asr_engine=engine,
                asr_model=model,
                template=form.cleaned_data["template"],
                glossary=form.cleaned_data["glossary"],
                language=form.cleaned_data["language"],
                protocol_language=form.cleaned_data["protocol_language"],
            )
            tasks.submit(m.pk)
            if _is_ajax(request):
                return JsonResponse({"redirect": m.get_absolute_url()})
            return redirect(m)
        if _is_ajax(request):
            return JsonResponse({"errors": form.errors.get_json_data()}, status=400)
    else:
        form = UploadForm()
    return render(request, "meetings/index.html", {
        "form": form,
        "meetings": Meeting.objects.all()[:20],
    })


# --- Аналитика: приводим JSON от GPT-1 к единому виду для шаблона -------------
def _text(item, *keys):
    if isinstance(item, dict):
        for k in keys:
            if item.get(k):
                return str(item[k])
        return ""
    return str(item)


def _analytics(analysis):
    if not analysis:
        return None
    a = analysis

    def simple(key, *fields):
        return [{"text": _text(i, *fields), "time": i.get("time", "") if isinstance(i, dict) else ""}
                for i in a.get(key) or [] if _text(i, *fields)]

    return {
        "participants": [
            (_text(p, "name") + (f" — {p['role']}" if isinstance(p, dict) and p.get("role") else ""))
            for p in a.get("participants") or [] if _text(p, "name")
        ],
        "decisions": simple("decisions", "text"),
        "agreements": simple("agreements", "text"),
        "tasks": [
            {"task": _text(t, "task", "text"), "owner": _text(t, "owner") or "не указано",
             "deadline": _text(t, "deadline") or "не указано",
             "time": t.get("time", "") if isinstance(t, dict) else ""}
            for t in a.get("tasks") or [] if _text(t, "task", "text")
        ],
        "risks": [
            {"text": _text(r, "text"), "severity": (r.get("severity", "") if isinstance(r, dict) else "").lower(),
             "time": r.get("time", "") if isinstance(r, dict) else ""}
            for r in a.get("risks") or [] if _text(r, "text")
        ],
        "kpi": [
            {"metric": _text(k, "metric", "text"), "value": _text(k, "value"),
             "time": k.get("time", "") if isinstance(k, dict) else ""}
            for k in a.get("kpi") or [] if _text(k, "metric", "text")
        ],
        "open_questions": [_text(q, "text") for q in a.get("open_questions") or [] if _text(q, "text")],
        "chunks": a.get("_chunks"),
    }


def _dur(seconds):
    if not seconds:
        return ""
    s = int(round(seconds))
    return f"{s // 60} мин {s % 60} с" if s >= 60 else f"{s} с"


def _cost(c):
    if not c:
        return None
    names = {"analysis": "GPT-1 · аналитик", "protocol": "GPT-2 · секретарь"}
    rows = [{"name": names.get(k, k), "calls": v["calls"], "input": v["input"], "output": v["output"],
             "usd": fmt_money(v.get("usd"))} for k, v in c.get("stages", {}).items()]
    return {
        "total": fmt_money(c["total_usd"]),
        "total_rub": f"≈ {c['total_rub']:.2f} ₽",
        "per_hour": fmt_money(c.get("per_hour_usd"), c.get("usd_rub")),
        "tokens": f"{c['tokens_in'] + c['tokens_out']:,}".replace(",", " "),
        "asr": fmt_money(c["asr_usd"]) if c["asr_usd"] else "0",
        "asr_note": c["asr_note"],
        "rows": rows,
        "price_known": c.get("llm_price_known", True),
        "rate": c.get("usd_rub"),
    }


def detail(request, pk):
    m = get_object_or_404(Meeting, pk=pk)
    t = m.timings or {}
    return render(request, "meetings/detail.html", {
        "m": m,
        "protocol_html": markdown_to_html(m.protocol),
        "analytics": _analytics(m.analysis),
        "transcript": [(fmt_ts(s["start"]), s["text"]) for s in m.segments],
        "duration": fmt_ts(m.duration) if m.duration else "",
        "template_title": PROTOCOL_TEMPLATES.get(m.template, {}).get("title", m.template),
        "t_asr": _dur(t.get("asr")),
        "t_llm": _dur((t.get("analysis") or 0) + (t.get("protocol") or 0)),
        "t_total": _dur(t.get("total")),
        "asr_speed": t.get("asr_speed"),
        "cost": _cost(t.get("cost")),
        "lang_label": {"ru": "русский", "en": "английский", "auto": "автоопределение"}.get(m.language, m.language)
                      + (" → протокол на английском" if m.protocol_language == "en" else ""),
    })


@require_GET
def status(request, pk):
    m = get_object_or_404(Meeting, pk=pk)
    tail = [(fmt_ts(s["start"]), s["text"]) for s in m.segments[-25:]]
    return JsonResponse({
        "status": m.status,
        "progress": m.progress,
        "stage": m.stage,
        "message": m.message,
        "error": m.error,
        "segments_count": len(m.segments),
        "tail": tail,
    })


def _safe_name(m, fallback):
    base = m.title or Path(m.original_name).stem
    return re.sub(r'[\\/:*?"<>|]+', "_", base).strip(" .") or fallback


def download_docx(request, pk):
    m = get_object_or_404(Meeting, pk=pk)
    if not m.docx:
        raise Http404("Документ ещё не готов")
    name = f"{_safe_name(m, 'protocol')}.docx"
    return FileResponse(m.docx.open("rb"), as_attachment=True, filename=name)


def download_txt(request, pk):
    m = get_object_or_404(Meeting, pk=pk)
    body = "\n".join(segments_to_lines(m.segments))
    resp = HttpResponse(body, content_type="text/plain; charset=utf-8")
    name = f"{_safe_name(m, 'transcript')}.txt"
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return resp


@require_POST
def delete(request, pk):
    m = get_object_or_404(Meeting, pk=pk)
    if m.is_active:
        return redirect(m)
    if m.file:
        m.file.delete(save=False)
    if m.docx:
        m.docx.delete(save=False)
    m.delete()
    return redirect("meetings:index")
