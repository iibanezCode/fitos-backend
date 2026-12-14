import smtplib
from email.message import EmailMessage
from typing import Protocol
from app.config import settings

class Mailer(Protocol):
    def send(self, recipient: str, purpose: str, token: str): ...
    def send_report(self, recipient: str, subject: str, body: str): ...
    def send_invitation(self, recipient: str, member_name: str, token: str, expires_at): ...


INVITATION_SUBJECT = 'Te han invitado a FitOS'


def invitation_text(member_name, token, expires_at):
    """The invitation email: the member's name, the link and the expiry date, and nothing about their data."""
    return (f'{member_name} te invita a colaborar como profesional en FitOS.\n'
            f'Abre este enlace: {settings.public_url}/invitacion/{token}\n'
            f'La invitación caduca el {expires_at.strftime("%d/%m/%Y")}.')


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
    def send_invitation(self, recipient, member_name, token, expires_at):
        message = EmailMessage()
        message['From'] = 'no-reply@fitos.local'
        message['To'] = recipient
        message['Subject'] = INVITATION_SUBJECT
        message.set_content(invitation_text(member_name, token, expires_at))
        with smtplib.SMTP(self.host, self.port, timeout=10) as smtp: smtp.send_message(message)

class Outbox:
    def __init__(self): self.messages = []; self.operator_messages = []; self.invitations = []
    def send_report(self, recipient, subject, body): self.operator_messages.append((recipient, subject, body))
    def send_invitation(self, recipient, member_name, token, expires_at):
        self.invitations.append((recipient, INVITATION_SUBJECT, invitation_text(member_name, token, expires_at)))
    def send(self, recipient, purpose, token): self.messages.append((recipient, purpose, token))

mailer = SmtpMailer()
def get_mailer(): return mailer
