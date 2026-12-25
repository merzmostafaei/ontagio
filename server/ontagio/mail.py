"""E-mail. Without a mail account in the settings, messages are only written to local files."""
import os
import re
import time
from email.message import EmailMessage


def build(sender, to, subject, text):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender or "Ontagio <no-reply@localhost>", to, re.sub(r"\s+", " ", subject)
    m.set_content(text)
    return m


class FileMailer:
    """The stand-in: one file per message, readable only by the owner. Nothing is sent."""
    real = False

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def send(self, to, subject, text):
        path = self.folder / f"{time.time_ns()}.txt"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"To: {to}\nSubject: {subject}\n\n{text}")


class MemoryMailer:
    """For the tests and demo mode."""
    real = False

    def __init__(self):
        self.box = []

    def send(self, to, subject, text):
        self.box.append({"ts": time.time(), "to": to, "subject": subject, "text": text})
        del self.box[:-50]
