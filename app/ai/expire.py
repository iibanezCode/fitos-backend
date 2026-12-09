"""Command entry point for the assistant conversation expiry sweep."""
from app.db import SessionLocal
from app.ai.expiry import sweep


def main() -> int:
    with SessionLocal() as db:
        return sweep(db)


if __name__ == '__main__':
    main()
