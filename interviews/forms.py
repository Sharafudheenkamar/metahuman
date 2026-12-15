from django import forms
from interviewers.models import Interviewer
from .models import Interview

class InterviewSetupForm(forms.ModelForm):
    class Meta:
        model = Interview
        fields = ["candidate_name", "interviewer", "interview_type", "difficulty", "duration"]
        widgets = {"duration": forms.NumberInput(attrs={"min": 5, "max": 15})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["interviewer"].queryset = Interviewer.objects.all()
        default = Interviewer.objects.filter(is_default=True).first()
        if default and not self.initial.get("interviewer"):
            self.initial["interviewer"] = default.pk
    def clean_duration(self):
        value = self.cleaned_data["duration"]
        if not 5 <= value <= 15:
            raise forms.ValidationError("Choose a duration from 5 to 15 minutes.")
        return value
    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.animation_mode = obj.interviewer.animation_mode
        obj.voice_mode = obj.interviewer.voice_mode
        if commit: obj.save()
        return obj
