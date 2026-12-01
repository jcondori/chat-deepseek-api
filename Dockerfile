FROM python:3.12-slim-bookworm

# Chrome flags: --no-sandbox because the container is the isolation;
# --password-store=basic so login (window) and serve (headless) read the same cookies.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    HOST=0.0.0.0 \
    PORT=8787 \
    PROFILE_DIR=/data/profile \
    CHROME_ARGS="--no-sandbox --password-store=basic --disable-dev-shm-usage --disable-gpu --disable-sync --disable-component-update"

# Google Chrome, not Playwright's Chromium: the site's anti-bot rejected the latter.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 tini xvfb x11vnc novnc websockify \
 && pip install --no-cache-dir playwright==1.65.2 \
 && playwright install --with-deps chrome \
 && rm -rf /var/lib/apt/lists/* /root/.cache \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin ds \
 && mkdir -p /data/profile && chown 10001:10001 /data/profile && chmod 700 /data/profile

COPY setup.py README.md /src/
COPY chat_deepseek_api /src/chat_deepseek_api
RUN pip install --no-cache-dir /src && rm -rf /src

COPY --chmod=755 docker/entrypoint.sh /entrypoint.sh
COPY tests/test_server.py /tests/test_server.py

USER 10001:10001
EXPOSE 8787
ENTRYPOINT ["tini", "--", "/entrypoint.sh"]
CMD ["serve"]
