import time
from alembic import command
from alembic.config import Config

def migrate():
    deadline = time.monotonic() + 30
    while True:
        try:
            command.upgrade(Config('alembic.ini'), 'head')
            return
        except Exception:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)

if __name__ == '__main__':
    migrate()
