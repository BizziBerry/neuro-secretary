from pathlib import Path

from django import forms

from core.audio import SUPPORTED_EXT
from core.prompts import PROTOCOL_TEMPLATES

# Режим → (движок, модель). Подписи видит пользователь.
QUALITY_CHOICES = [
    ("fast", "Быстро — Whisper small (локально)"),
    ("balanced", "Баланс — Whisper medium (локально)"),
    ("accurate", "Точно — Whisper large-v3-turbo (лучше с GPU)"),
]
QUALITY_MAP = {
    "fast": ("local", "small"),
    "balanced": ("local", "medium"),
    "accurate": ("local", "large-v3-turbo"),
}


class UploadForm(forms.Form):
    file = forms.FileField(label="Запись встречи")
    title = forms.CharField(label="Название", max_length=200, required=False,
                            widget=forms.TextInput(attrs={"placeholder": "Например: Планёрка отдела 02.12"}))
    glossary = forms.CharField(
        label="Имена и термины (необязательно)", required=False, max_length=1000,
        widget=forms.Textarea(attrs={
            "rows": 2,
            "placeholder": "Фамилии участников, названия компаний, термины — через запятую. "
                           "Например: Кравцов, Чернышенко, Хуснуллин, Решетников, ЕГЭ, Минфин",
        }),
        help_text="Помогает правильно распознать и написать имена.",
    )
    quality = forms.ChoiceField(label="Распознавание", choices=QUALITY_CHOICES, initial="fast")
    language = forms.ChoiceField(
        label="Язык записи",
        choices=[("ru", "Русский"), ("en", "English"), ("auto", "Определить автоматически")],
        initial="ru",
    )
    protocol_language = forms.ChoiceField(
        label="Язык протокола",
        choices=[("ru", "Русский"), ("en", "English")],
        initial="ru",
    )
    template = forms.ChoiceField(
        label="Формат протокола",
        choices=[(k, v["title"]) for k, v in PROTOCOL_TEMPLATES.items()],
        initial="standard",
    )

    def clean_file(self):
        f = self.cleaned_data["file"]
        ext = Path(f.name).suffix.lower()
        if ext not in SUPPORTED_EXT:
            raise forms.ValidationError(
                f"Формат {ext or 'без расширения'} не поддерживается. "
                f"Подходят: {', '.join(sorted(e.lstrip('.') for e in SUPPORTED_EXT))}."
            )
        return f
