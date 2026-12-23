from django.urls import path

from . import views

app_name = "meetings"

urlpatterns = [
    path("", views.index, name="index"),
    path("m/<int:pk>/", views.detail, name="detail"),
    path("m/<int:pk>/status/", views.status, name="status"),
    path("m/<int:pk>/docx/", views.download_docx, name="docx"),
    path("m/<int:pk>/txt/", views.download_txt, name="txt"),
    path("m/<int:pk>/delete/", views.delete, name="delete"),
]
