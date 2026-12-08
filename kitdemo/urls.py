from django.urls import path

from kitdemo import views

urlpatterns = [
    path("", views.note_list, name="note-list"),
    path("notes/<int:note_id>", views.note_detail, name="note-detail"),
]
