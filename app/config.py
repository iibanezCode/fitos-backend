import os

class Settings:
    database_url = os.getenv('FITOS_DATABASE_URL', 'postgresql+psycopg://fitos:fitos-dev-only@db:5432/fitos')
    smtp_host = os.getenv('FITOS_SMTP_HOST', 'mailpit')
    smtp_port = int(os.getenv('FITOS_SMTP_PORT', '1025'))
    public_url = os.getenv('FITOS_PUBLIC_URL', 'http://localhost:8080')
    allowed_origins = os.getenv('FITOS_ALLOWED_ORIGINS', 'http://localhost:8080,http://127.0.0.1:8080').split(',')
    cookie_secure = os.getenv('FITOS_COOKIE_SECURE', 'false').lower() in ('true', '1', 'yes')

settings = Settings()
