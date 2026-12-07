import socket
from aiosmtpd.controller import Controller
from app.mail import SmtpMailer

def test_smtp_mailer_delivers_to_the_configured_server():
    class Handler:
        messages = []
        async def handle_DATA(self, server, session, envelope):
            self.messages.append(envelope.content)
            return '250 OK'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    handler = Handler(); controller = Controller(handler, hostname='127.0.0.1', port=port)
    controller.start()
    try:
        SmtpMailer('127.0.0.1', port).send('test@example.com', 'verify', 'abc')
        assert len(handler.messages) == 1 and b'/verify-email?token=abc' in handler.messages[0]
    finally: controller.stop()
