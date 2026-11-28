"""Alerts for failed runs: Slack webhook and/or email, always also logged.

Channels are switched on by settings: SLACK_WEBHOOK_URL for Slack, SMTP_HOST and
ALERT_EMAIL_TO for email. With neither set, the alert is only logged (the stub used in
development and tests). A failure to deliver an alert is logged and never hides the original
pipeline error.
"""

from __future__ import annotations

import json
import logging
import smtplib
import urllib.request
from email.message import EmailMessage

from funnel_etl.log import log_event
from funnel_etl.settings import Settings


class Alerter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, subject: str, body: str) -> list[str]:
        """Send the alert on every configured channel. Returns the channels that succeeded."""
        log_event("ALERT " + subject, level=logging.ERROR, alert_body=body)
        delivered = ["log"]
        if self.settings.slack_webhook_url:
            delivered += self._try("slack", self._slack, subject, body)
        if self.settings.smtp_host and self.settings.alert_email_to:
            delivered += self._try("email", self._email, subject, body)
        return delivered

    def _try(self, channel: str, sender, subject: str, body: str) -> list[str]:
        try:
            sender(subject, body)
        except Exception as exc:  # never let alerting mask the real error
            log_event("alert delivery failed", level=logging.ERROR, channel=channel, error=str(exc))
            return []
        return [channel]

    def _slack(self, subject: str, body: str) -> None:
        url = self.settings.slack_webhook_url.get_secret_value()
        payload = json.dumps({"text": f"*{subject}*\n{body}"}).encode("utf-8")
        request = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()

    def _email(self, subject: str, body: str) -> None:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.settings.smtp_user or "funnel-etl@localhost"
        message["To"] = self.settings.alert_email_to
        message.set_content(body)
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=10) as smtp:
            if self.settings.smtp_user and self.settings.smtp_password:
                smtp.starttls()
                smtp.login(self.settings.smtp_user, self.settings.smtp_password.get_secret_value())
            smtp.send_message(message)
