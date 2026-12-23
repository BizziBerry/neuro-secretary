"""
Учёт токенов и стоимости обработки.

Цены OpenAI (USD), проверены 02.12.2026 на developers.openai.com.
Цены меняются: при необходимости переопределите их в .env
(LLM_PRICE_INPUT / LLM_PRICE_OUTPUT за 1 млн токенов, USD_RUB).
Распознавание речи локальное и ничего не стоит.
"""
from __future__ import annotations

import os
import threading

# $ за 1 млн токенов: (вход, выход)
LLM_PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
}



def _f(name: str) -> float | None:
    try:
        v = os.environ.get(name, "").strip()
        return float(v) if v else None
    except ValueError:
        return None


def usd_rub() -> float:
    return _f("USD_RUB") or 80.0


def llm_price(model: str) -> tuple[float, float] | None:
    pin, pout = _f("LLM_PRICE_INPUT"), _f("LLM_PRICE_OUTPUT")
    if pin is not None and pout is not None:
        return pin, pout
    for name, price in LLM_PRICES.items():  # gpt-4o-mini-2024-07-18 → gpt-4o-mini
        if model == name or model.startswith(name + "-2"):
            return price
    return None



class Usage:
    """Потокобезопасный счётчик токенов по этапам (GPT-1 работает в несколько потоков)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.stages: dict[str, dict] = {}

    def add(self, stage: str, response) -> None:
        u = getattr(response, "usage", None)
        if u is None:
            return
        with self._lock:
            s = self.stages.setdefault(stage, {"calls": 0, "input": 0, "output": 0})
            s["calls"] += 1
            s["input"] += int(getattr(u, "prompt_tokens", 0) or 0)
            s["output"] += int(getattr(u, "completion_tokens", 0) or 0)


def summarize(usage: Usage, llm_model: str, duration: float) -> dict:
    """Итоговая стоимость GPT по токенам."""
    price = llm_price(llm_model)
    stages = {}
    llm_usd = 0.0
    for name, s in usage.stages.items():
        cost = (s["input"] * price[0] + s["output"] * price[1]) / 1e6 if price else None
        stages[name] = {**s, "usd": cost}
        llm_usd += cost or 0.0

    asr_usd = 0.0
    asr_note = "локально — бесплатно"

    total = llm_usd
    tokens_in = sum(s["input"] for s in usage.stages.values())
    tokens_out = sum(s["output"] for s in usage.stages.values())
    rate = usd_rub()
    return {
        "stages": stages,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "llm_usd": llm_usd,
        "llm_price_known": price is not None,
        "asr_usd": asr_usd,
        "asr_note": asr_note,
        "total_usd": total,
        "total_rub": total * rate,
        "usd_rub": rate,
        # Сколько стоил бы час такой записи — удобно для отчёта и сравнения режимов
        "per_hour_usd": total / duration * 3600 if duration else None,
    }


def fmt_money(usd: float | None, rate: float | None = None) -> str:
    if usd is None:
        return "—"
    s = f"${usd:.4f}" if usd < 0.1 else f"${usd:.2f}"
    if rate:
        s += f" ≈ {usd * rate:.2f} ₽"
    return s
