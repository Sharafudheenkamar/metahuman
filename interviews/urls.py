from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("setup/", views.setup, name="interview-setup"),
    path("history/", views.history, name="interview-history"),
    path("<int:pk>/", views.detail, name="interview-detail"),
    path("<int:pk>/respond/", views.respond, name="interview-respond"),
    path("<int:pk>/cancel-turn/", views.cancel_turn, name="interview-cancel-turn"),
    path("<int:pk>/audio/<uuid:turn_id>/<str:filename>/", views.audio_chunk, name="interview-audio-chunk"),
]
