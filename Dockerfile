FROM python:3.11-slim

RUN pip install --no-cache-dir "django>=4.2,<5.0" django-cors-headers flask numpy requests claude-agent-sdk ruff \
    https://github.com/fistu4088/limbic/archive/ff5aedcb32ffbb28b951277c8fc2e7d379c43ad5.tar.gz

# TikTok LIVE reader (canli_tiktok.py, unofficial, off until opened): the library and everything it pulls
# in, pinned, so a new upstream release never lands unseen
RUN pip install --no-cache-dir TikTokLive==7.0.1 TikTokLiveProto==0.2.2 EulerApiSdk==0.1.0 betterproto2==0.9.1 \
    protobuf==7.37.0 protobuf3-to-dict==0.1.5 httpx==0.28.1 httpcore==1.0.9 websockets==17.4 websockets_proxy==0.1.3 \
    python-socks==3.2.2 pyee==13.0.1 mashumaro==3.23 async-timeout==5.0.1 ffmpy==1.0.0 python-dateutil==2.9.0.post0 \
    six==1.17.0

# node runs the page-script tests (tests/test_r4, test_r5, test_outside_page); without it they skip
RUN apt-get update && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Claude CLI refuses bypassPermissions as root
RUN useradd -m app && install -d -o app -g app /app
USER app
WORKDIR /app
# The image carries the code; docker-compose.yml bind-mounts the checkout
# over it, so local runs see live code.
COPY --chown=app:app . /app

CMD ["sh", "-c", "cd environment/frontend_server && python manage.py migrate --run-syncdb >/dev/null 2>&1; python manage.py runserver 0.0.0.0:8000 >/tmp/django.log 2>&1 & cd /app/reverie/backend_server && exec python reverie.py"]
