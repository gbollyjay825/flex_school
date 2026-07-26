from __future__ import annotations

from django.urls import path

from apps.lending.views import FlexFeesHandoffView

urlpatterns = [
    path(
        "public/payment-links/<str:token>/flexfees-handoffs",
        FlexFeesHandoffView.as_view(),
        name="lending-flexfees-handoff",
    ),
]
