from django.urls import path

from api import views

urlpatterns = [
    path("api/health/", views.health),
    path("api/routes/", views.routes_view),
    path("api/heatmap/", views.heatmap_view),
]
