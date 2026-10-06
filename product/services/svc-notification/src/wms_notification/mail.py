"""Sending e-mail. Mailpit in development, a real relay elsewhere; both are plain SMTP.

Credentials come from OpenBao (``secret/wms/<env>/smtp``), never from the environment.
"""

from __future__ import annotations

import asyncio
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

from wms_common.openbao import OpenBaoClient


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    sender: str
    username: str = ""
    password: str = ""
    starttls: bool = False


@dataclass(frozen=True)
class OutgoingEmail:
    to: list[str]
    subject: str
    text: str
    html: str | None = None


class Mailer(Protocol):
    async def send(self, message: OutgoingEmail) -> None: ...


async def load_smtp_config(openbao: OpenBaoClient, env: str) -> SmtpConfig:
    data = await openbao.read(f"wms/{env}/smtp")
    return SmtpConfig(
        host=data["host"],
        port=int(data["port"]),
        sender=data["from"],
        username=data.get("username", ""),
        password=data.get("password", ""),
        starttls=data.get("starttls", "false").lower() == "true",
    )


def build_message(sender: str, message: OutgoingEmail) -> EmailMessage:
    email = EmailMessage()
    # EmailMessage rejects line breaks in header values, which closes the header-injection door.
    email["From"] = sender
    email["To"] = ", ".join(message.to)
    email["Subject"] = message.subject
    email.set_content(message.text)
    if message.html:
        email.add_alternative(message.html, subtype="html")
    return email


class SmtpMailer:
    def __init__(self, config: SmtpConfig, *, timeout_s: float = 10.0) -> None:
        self._config = config
        self._timeout_s = timeout_s

    async def send(self, message: OutgoingEmail) -> None:
        email = build_message(self._config.sender, message)
        await asyncio.to_thread(self._send_blocking, email)

    def _send_blocking(self, email: EmailMessage) -> None:
        cfg = self._config
        with smtplib.SMTP(cfg.host, cfg.port, timeout=self._timeout_s) as smtp:
            if cfg.starttls:
                smtp.starttls()
            if cfg.username:
                smtp.login(cfg.username, cfg.password)
            smtp.send_message(email)
