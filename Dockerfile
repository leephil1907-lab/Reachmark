FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gosu restic nodejs npm && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-audit.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Optional: set --build-arg INSTALL_AUDIT_BROWSER=1 to add Chromium for rendered
# screenshots, tap-target checks and layout evidence. The HTTP audit works without it.
ARG INSTALL_AUDIT_BROWSER=0
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN if [ "$INSTALL_AUDIT_BROWSER" = "1" ]; then \
      pip install --no-cache-dir -r requirements-audit.txt \
      && playwright install --with-deps chromium; \
    fi
COPY package.json package-lock.json ./
COPY frontend ./frontend
RUN npm ci && npm run build
COPY web ./web
COPY agents ./agents
COPY crew ./crew
COPY scripts ./scripts
COPY robots.txt ./
COPY templates ./templates
COPY static ./static
# AI crew assets: vendored playbooks (attributed, unmodified), the facts-only
# knowledge base the receptionist answers from, and the offline demo fixtures.
COPY skills ./skills
COPY knowledge ./knowledge
COPY fixtures ./fixtures
RUN groupadd --system reachmark && useradd --system --gid reachmark --home-dir /app --no-create-home reachmark \
    && mkdir -p /data /backups \
    && chown -R reachmark:reachmark /app /data /backups
ARG RELEASE_SHA=local
ENV RELEASE_SHA=$RELEASE_SHA DATABASE_PATH=/data/reachmark.sqlite3 PORT=8000 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/healthz',timeout=4)"
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["sh", "/app/scripts/railway-start.sh"]
