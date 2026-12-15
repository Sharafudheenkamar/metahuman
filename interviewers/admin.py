from django.contrib import admin
from .models import Interviewer
@admin.register(Interviewer)
class InterviewerAdmin(admin.ModelAdmin):
    list_display = ("name", "animation_mode", "voice_mode", "is_default", "updated_at")
    list_filter = ("animation_mode", "voice_mode", "is_default")
    search_fields = ("name", "description")
