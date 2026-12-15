from django.urls import path
from webrtc.consumers import InterviewSignalingConsumer

websocket_urlpatterns = [
    path("ws/interviews/<int:interview_id>/signal/", InterviewSignalingConsumer.as_asgi()),
]
