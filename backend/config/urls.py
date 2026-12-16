from django.urls import path

from routing import views

urlpatterns = [
    path("api/health", views.health),
    path("api/geocode", views.geocode_view),
    path("api/plan", views.plan_view),
    path("api/heatmap", views.heatmap_view),
]
# The React app (index.html + assets) is served from the site root by WhiteNoise.
