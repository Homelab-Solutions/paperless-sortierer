FROM mirror.gcr.io/library/python:3.15-slim
LABEL org.opencontainers.image.source="https://github.com/Homelab-Solutions/paperless-sortierer"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Berlin DATEN_DIR=/app/data PORT=3014
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gosu && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py verwaltung.py package.json ./
COPY sortierer/ ./sortierer/
COPY web/ ./web/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 755 /usr/local/bin/docker-entrypoint.sh
ENV DATA_DIR=/app/data
VOLUME /app/data
EXPOSE 3014
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','3014')+'/healthz',timeout=4)"
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-I", "app.py"]
