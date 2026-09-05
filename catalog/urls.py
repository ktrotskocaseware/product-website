from django.urls import path
from django.views.generic import RedirectView

from .views import add_review, catalog, conditioner_detail, conditioner_detail_legacy

urlpatterns = [
    path("", catalog, name="catalog"),
    # The compare feature was removed; keep the old URL working as a redirect
    # instead of a 404 for anyone who bookmarked or linked to it.
    path("compare/", RedirectView.as_view(pattern_name="catalog", permanent=True)),
    path("<int:conditioner_id>/", conditioner_detail_legacy, name="conditioner_detail_legacy"),
    path("<int:conditioner_id>/review/", add_review, name="add_review"),
    path("<slug:slug>/", conditioner_detail, name="conditioner_detail"),
]
