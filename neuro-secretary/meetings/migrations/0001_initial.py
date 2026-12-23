from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Meeting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, max_length=200, verbose_name="Название")),
                ("original_name", models.CharField(max_length=255, verbose_name="Исходный файл")),
                ("file", models.FileField(blank=True, max_length=500, upload_to="uploads/%Y/%m/", verbose_name="Файл")),
                ("asr_engine", models.CharField(default="local", max_length=20)),
                ("asr_model", models.CharField(default="small", max_length=50)),
                ("template", models.CharField(default="standard", max_length=20)),
                ("status", models.CharField(
                    choices=[("queued", "В очереди"), ("processing", "Обработка"),
                             ("done", "Готово"), ("error", "Ошибка")],
                    default="queued", max_length=20)),
                ("stage", models.CharField(blank=True, max_length=20)),
                ("progress", models.PositiveSmallIntegerField(default=0)),
                ("message", models.CharField(blank=True, max_length=255)),
                ("duration", models.FloatField(blank=True, null=True, verbose_name="Длительность, с")),
                ("engine_info", models.CharField(blank=True, max_length=255)),
                ("segments", models.JSONField(blank=True, default=list)),
                ("analysis", models.JSONField(blank=True, null=True)),
                ("protocol", models.TextField(blank=True)),
                ("docx", models.FileField(blank=True, max_length=500, upload_to="results/")),
                ("timings", models.JSONField(blank=True, default=dict)),
                ("warning", models.TextField(blank=True)),
                ("error", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name": "Встреча",
                "verbose_name_plural": "Встречи",
                "ordering": ["-created_at"],
            },
        ),
    ]
