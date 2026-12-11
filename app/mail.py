import smtplib
from email.message import EmailMessage
from typing import Protocol
from app.config import settings

class Mailer(Protocol):
    def send(self, recipient: str, purpose: str, token: str): ...
    def send_report(self, recipient: str, subject: str, body: str): ...

class SmtpMailer:
    def __init__(self, host=None, port=None):
        self.host = host or settings.smtp_host
        self.port = port or settings.smtp_port
    def send(self, recipient, purpose, token):
        message = EmailMessage()
        message['From'] = 'no-reply@fitos.local'
        message['To'] = recipient
        message['Subject'] = 'Verifica tu correo' if purpose == 'verify' else 'Restablece tu contraseña'
        path = 'verify-email' if purpose == 'verify' else 'reset-password'
        message.set_content(f'Abre este enlace: {settings.public_url}/{path}?token={token}')
        with smtplib.SMTP(self.host, self.port) as smtp: smtp.send_message(message)
    def send_report(self, recipient, subject, body):
        message = EmailMessage()
        message['From'] = 'no-reply@fitos.local'
        message['To'] = recipient
        message['Subject'] = subject
        message.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp: smtp.send_message(message)

class Outbox:
    def __init__(self): self.messages = []; self.operator_messages = []
    def send_report(self, recipient, subject, body): self.operator_messages.append((recipient, subject, body))
    def send(self, recipient, purpose, token): self.messages.append((recipient, purpose, token))

mailer = SmtpMailer()
def get_mailer(): return mailer
