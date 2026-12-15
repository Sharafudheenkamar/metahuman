from django.urls import path
from . import views
urlpatterns = [
    path("", views.list_interviewers, name="interviewer-list"),
    path("new/", views.edit_interviewer, name="interviewer-create"),
    path("<int:pk>/edit/", views.edit_interviewer, name="interviewer-edit"),
    path("<int:pk>/default/", views.set_default, name="interviewer-default"),
    path("<int:pk>/delete/", views.delete_interviewer, name="interviewer-delete"),
    path("<int:pk>/voice-preview/", views.voice_preview, name="interviewer-voice-preview"),
]
