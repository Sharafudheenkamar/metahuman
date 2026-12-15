from django.conf import settings
from django.db import models
from django.utils import timezone
from interviewers.models import Interviewer

class Interview(models.Model):
    STATUS = [("planned", "Planned"), ("active", "Active"), ("completed", "Completed"), ("cancelled", "Cancelled")]
    TYPES = [("general", "General"), ("technical", "Technical")]
    DIFFICULTIES = [("beginner", "Beginner"), ("intermediate", "Intermediate"), ("advanced", "Advanced")]
    candidate_name = models.CharField(max_length=160)
    interviewer = models.ForeignKey(Interviewer, on_delete=models.PROTECT, related_name="interviews")
    interview_type = models.CharField(max_length=16, choices=TYPES, default="general")
    difficulty = models.CharField(max_length=16, choices=DIFFICULTIES, default="intermediate")
    duration = models.PositiveSmallIntegerField(default=5, help_text="Planned duration in minutes")
    animation_mode = models.CharField(max_length=16, choices=Interviewer.ANIMATION_CHOICES)
    voice_mode = models.CharField(max_length=16, choices=Interviewer.VOICE_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS, default="planned", db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def start(self):
        self.status = "active"
        self.started_at = timezone.now()
        self.save(update_fields=["status", "started_at"])

    def finish(self):
        self.status = "completed"
        self.ended_at = timezone.now()
        self.save(update_fields=["status", "ended_at"])

    def __str__(self):
        return f"{self.candidate_name} — {self.created_at:%Y-%m-%d}"

class InterviewMessage(models.Model):
    SPEAKERS = [("interviewer", "Interviewer"), ("candidate", "Candidate"), ("system", "System")]
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name="messages")
    speaker = models.CharField(max_length=16, choices=SPEAKERS)
    message = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    class Meta:
        ordering = ["timestamp", "id"]
        indexes = [models.Index(fields=["interview", "timestamp"])]
