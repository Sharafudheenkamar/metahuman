from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from .forms import InterviewerForm
from .models import Interviewer

@login_required
def list_interviewers(request):
    return render(request, "interviewers/list.html", {"interviewers": Interviewer.objects.all()})

@login_required
def edit_interviewer(request, pk=None):
    obj = get_object_or_404(Interviewer, pk=pk) if pk else None
    form = InterviewerForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            item = form.save()
            if request.POST.get("make_default"):
                Interviewer.objects.exclude(pk=item.pk).filter(is_default=True).update(is_default=False)
                item.is_default = True
                item.save(update_fields=["is_default"])
        messages.success(request, "Interviewer saved.")
        return redirect("interviewer-list")
    return render(request, "interviewers/form.html", {"form": form, "item": obj})

@login_required
def set_default(request, pk):
    if request.method != "POST":
        return redirect("interviewer-list")
    with transaction.atomic():
        Interviewer.objects.exclude(pk=pk).filter(is_default=True).update(is_default=False)
        item = get_object_or_404(Interviewer, pk=pk)
        item.is_default = True
        item.save(update_fields=["is_default"])
    messages.success(request, f"{item.name} is now the default interviewer.")
    return redirect("interviewer-list")

@login_required
def delete_interviewer(request, pk):
    item = get_object_or_404(Interviewer, pk=pk)
    if request.method == "POST":
        item.delete()
        messages.success(request, "Interviewer deleted.")
        return redirect("interviewer-list")
    return render(request, "interviewers/delete.html", {"item": item})

@login_required
def voice_preview(request, pk):
    interviewer = get_object_or_404(Interviewer, pk=pk)
    if not interviewer.voice_permission_confirmed:
        return JsonResponse({"error": "Voice media has no recorded use permission."}, status=403)
    media = interviewer.voice_sample if interviewer.voice_mode == "clone" else interviewer.original_audio
    if not media:
        return JsonResponse({"error": "No authorized voice preview is uploaded."}, status=404)
    return FileResponse(media.open("rb"), filename=media.name.rsplit("/", 1)[-1])
