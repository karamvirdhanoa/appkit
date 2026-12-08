"""The example app's two pages: the signed-in person's notes, and one note with its
tags. Every read goes through the shared guard (contract C8): someone else's note
answers "not found", exactly as a missing one (BR7.1). A new tag takes its note's
owner on the server; an `owner` value in the form is ignored (BR7.2)."""

from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from appkit.records import for_person, get_for_person
from kitdemo.forms import NoteForm, TagForm
from kitdemo.models import Note, NoteTag


@require_http_methods(["GET", "POST"])
def note_list(request):
    form = NoteForm()
    if request.method == "POST":
        form = NoteForm(request.POST)
        if form.is_valid():
            Note.objects.create(owner=request.user, text=form.cleaned_data["text"])
            return redirect("note-list")
    notes = for_person(Note.objects.all(), request.user)
    return render(request, "kitdemo/note_list.html", {"notes": notes, "form": form})


@require_http_methods(["GET", "POST"])
def note_detail(request, note_id):
    note = get_for_person(Note, note_id, request.user)
    form = TagForm()
    if request.method == "POST":
        form = TagForm(request.POST)
        if form.is_valid():
            NoteTag.for_note(note, form.cleaned_data["label"]).save()
            return redirect("note-detail", note_id=note.pk)
    tags = for_person(note.tags.all(), request.user)
    return render(request, "kitdemo/note_detail.html", {"note": note, "tags": tags, "form": form})
