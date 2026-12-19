FROM python:3.11-slim

WORKDIR /app
COPY relay/noah_relay.py /app/noah_relay.py

ENV PYTHONUNBUFFERED=1 \
    NOAH_RELAY_HOST=0.0.0.0 \
    NOAH_RELAY_PORT=8780

RUN useradd --system --no-create-home noahrelay \
    && install -d -m 0700 -o noahrelay /var/lib/noah-api \
    && printf '{}\n' > /var/lib/noah-api/nodes.json \
    && chown noahrelay /var/lib/noah-api/nodes.json \
    && chmod 0600 /var/lib/noah-api/nodes.json
USER noahrelay

EXPOSE 8780

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8780/health', timeout=3)" || exit 1

CMD ["python3", "/app/noah_relay.py"]
