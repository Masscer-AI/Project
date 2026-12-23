from django.urls import path

from .views import resend_webhook

app_name = "email_replies"

urlpatterns = [
    path("resend/webhook/", resend_webhook, name="resend_webhook"),
]
