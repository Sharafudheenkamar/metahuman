from django.contrib import admin
from .models import Interview, InterviewMessage
class MessageInline(admin.TabularInline):
    model = InterviewMessage
    extra = 0
@admin.register(Interview)
class InterviewAdmin(admin.ModelAdmin):
    list_display = ("candidate_name", "interviewer", "interview_type", "status", "created_at")
    list_filter = ("status", "interview_type", "difficulty")
    search_fields = ("candidate_name",)
    inlines = [MessageInline]
