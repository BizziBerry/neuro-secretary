from django.db import models
from django.urls import reverse


class Meeting(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "В очереди"
        PROCESSING = "processing", "Обработка"
        DONE = "done", "Готово"
        ERROR = "error", "Ошибка"

    title = models.CharField("Название", max_length=200, blank=True)
    original_name = models.CharField("Исходный файл", max_length=255)
    file = models.FileField("Файл", upload_to="uploads/%Y/%m/", max_length=500, blank=True)

    # Параметры обработки
    asr_engine = models.CharField(max_length=20, default="local")
    asr_model = models.CharField(max_length=50, default="small")
    template = models.CharField(max_length=20, default="standard")
    glossary = models.TextField("Имена и термины", blank=True)
    language = models.CharField("Язык записи", max_length=10, default="ru")
    protocol_language = models.CharField("Язык протокола", max_length=10, default="ru")

    # Ход обработки
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    stage = models.CharField(max_length=20, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)

    # Результаты
    duration = models.FloatField("Длительность, с", null=True, blank=True)
    engine_info = models.CharField(max_length=255, blank=True)
    segments = models.JSONField(default=list, blank=True)
    analysis = models.JSONField(null=True, blank=True)
    protocol = models.TextField(blank=True)
    docx = models.FileField(upload_to="results/", max_length=500, blank=True)
    timings = models.JSONField(default=dict, blank=True)
    warning = models.TextField(blank=True)
    error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Встреча"
        verbose_name_plural = "Встречи"

    def __str__(self):
        return self.display_title

    @property
    def display_title(self):
        if self.title:
            return self.title
        stem, _, ext = self.original_name.rpartition(".")
        return stem if stem and len(ext) <= 5 else self.original_name

    @property
    def is_active(self):
        return self.status in (self.Status.QUEUED, self.Status.PROCESSING)

    def get_absolute_url(self):
        return reverse("meetings:detail", args=[self.pk])
