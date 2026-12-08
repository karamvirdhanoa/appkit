"""The example app's two forms. Checked on the server; neither has an owner field."""

from django import forms

from kitdemo.models import NOTE_TEXT_MAX, TAG_LABEL_MAX


class NoteForm(forms.Form):
    text = forms.CharField(
        label="Note",
        max_length=NOTE_TEXT_MAX,
        widget=forms.TextInput(attrs={"data-testid": "note-text-input"}),
    )


class TagForm(forms.Form):
    label = forms.CharField(
        label="Tag",
        max_length=TAG_LABEL_MAX,
        widget=forms.TextInput(attrs={"data-testid": "tag-label-input"}),
    )
