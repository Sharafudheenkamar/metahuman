from django.db import models
from django.db.models import Q

class Interviewer(models.Model):
    ANIMATION_CHOICES = [("image", "Custom image animation"), ("video", "Video-driven lip sync"), ("prerecorded", "Prerecorded video")]
    VOICE_CHOICES = [("piper", "Piper voice"), ("original", "Original recorded audio"), ("clone", "Authorized voice sample")]
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="interviewers/images/", blank=True)
    processed_image = models.ImageField(upload_to="processed/images/", blank=True)
    video = models.FileField(upload_to="interviewers/videos/", blank=True)
    original_audio = models.FileField(upload_to="interviewers/audio/", blank=True)
    voice_sample = models.FileField(upload_to="interviewers/voice_samples/", blank=True)
    voice_profile = models.JSONField(default=dict, blank=True)
    animation_mode = models.CharField(max_length=16, choices=ANIMATION_CHOICES, default="image")
    voice_mode = models.CharField(max_length=16, choices=VOICE_CHOICES, default="piper")
    voice_permission_confirmed = models.BooleanField(default=False, help_text="Confirm you have the speaker’s informed permission to use uploaded voice media.")
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["is_default"], condition=Q(is_default=True), name="one_default_interviewer")]
        indexes = [models.Index(fields=["name"]), models.Index(fields=["is_default"])]

    def delete(self, *args, **kwargs):
        # Remove the interviewer's stored uploads only when the record itself is deleted.
        stored_files = [getattr(self, field).name for field in
                        ("image", "processed_image", "video", "original_audio", "voice_sample")
                        if getattr(self, field)]
        result = super().delete(*args, **kwargs)
        for name in stored_files:
            self.image.storage.delete(name)
        return result

    def __str__(self):
        return self.name
