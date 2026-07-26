from __future__ import annotations

from django.urls import path

from apps.communications import views

app_name = "communications"

urlpatterns = [
    path(
        "schools/<uuid:school_id>/message-templates",
        views.MessageTemplateListCreateView.as_view(),
        name="message-template-list",
    ),
    path(
        "schools/<uuid:school_id>/message-templates/<uuid:template_id>",
        views.MessageTemplateDetailView.as_view(),
        name="message-template-detail",
    ),
    path(
        "schools/<uuid:school_id>/message-templates/<uuid:template_id>/versions",
        views.MessageTemplateVersionView.as_view(),
        name="message-template-version",
    ),
    path(
        "schools/<uuid:school_id>/message-templates/<uuid:template_id>/approve",
        views.MessageTemplateApproveView.as_view(),
        name="message-template-approve",
    ),
    path(
        "schools/<uuid:school_id>/message-templates/<uuid:template_id>/retire",
        views.MessageTemplateRetireView.as_view(),
        name="message-template-retire",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs",
        views.MessageJobListCreateView.as_view(),
        name="message-job-list",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs/<uuid:job_id>",
        views.MessageJobDetailView.as_view(),
        name="message-job-detail",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs/<uuid:job_id>/recipients",
        views.MessageJobRecipientListView.as_view(),
        name="message-job-recipients",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs/<uuid:job_id>/preview",
        views.MessageJobPreviewView.as_view(),
        name="message-job-preview",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs/<uuid:job_id>/dispatch",
        views.MessageJobDispatchView.as_view(),
        name="message-job-dispatch",
    ),
    path(
        "schools/<uuid:school_id>/message-jobs/<uuid:job_id>/cancel",
        views.MessageJobCancelView.as_view(),
        name="message-job-cancel",
    ),
    path(
        "schools/<uuid:school_id>/delivery-attempts",
        views.DeliveryAttemptListView.as_view(),
        name="delivery-attempt-list",
    ),
    path(
        "schools/<uuid:school_id>/delivery-attempts/<uuid:attempt_id>/retry",
        views.DeliveryRetryView.as_view(),
        name="delivery-attempt-retry",
    ),
    path(
        "schools/<uuid:school_id>/message-suppressions",
        views.SuppressionListCreateView.as_view(),
        name="message-suppression-list",
    ),
    path(
        "webhooks/resend",
        views.ResendWebhookView.as_view(),
        name="resend-webhook",
    ),
    path(
        "webhooks/meta",
        views.MetaWebhookView.as_view(),
        name="meta-webhook",
    ),
]
