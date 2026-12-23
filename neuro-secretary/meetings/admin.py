from django.contrib import admin

from .models import Meeting


@admin.register(Meeting)
class MeetingAdmin(admin.ModelAdmin):
    list_display = ("display_title", "status", "progress", "asr_model", "duration", "created_at")
    list_filter = ("status", "asr_engine", "template")
    search_fields = ("title", "original_name", "protocol")
