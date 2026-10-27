FROM python:3.11-slim

RUN pip install --no-cache-dir "django>=4.2,<5.0" django-cors-headers flask numpy requests claude-agent-sdk \
    https://github.com/fistu4088/limbic/archive/bd2a56f948126443240896f6541236214d9be4d1.tar.gz

# Claude CLI refuses bypassPermissions as root
RUN useradd -m app
USER app
WORKDIR /app

CMD ["sh", "-c", "cd environment/frontend_server && python manage.py migrate --run-syncdb >/dev/null 2>&1; python manage.py runserver 0.0.0.0:8000 >/tmp/django.log 2>&1 & cd /app/reverie/backend_server && exec python reverie.py"]
