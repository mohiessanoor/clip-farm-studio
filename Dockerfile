FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# CPU torch first. The default torch wheel pulls CUDA libraries this cook does not use.
# The constraint keeps the later install from replacing it.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && pip freeze | grep '^torch==' > /tmp/constraints.txt \
    && mkdir -p /tmp/fake-triton \
    && printf '%s\n' 'from setuptools import setup' 'setup(name="triton", version="3.9.0")' > /tmp/fake-triton/setup.py \
    && pip install --no-cache-dir /tmp/fake-triton \
    && pip install --no-cache-dir -c /tmp/constraints.txt \
        "fastapi>=0.115" \
        "uvicorn[standard]>=0.32" \
        "httpx>=0.27" \
        "psycopg[binary]>=3.2" \
        "redis>=5" \
        "rq>=2" \
        "google-genai>=1.0" \
        "faster-whisper>=1.1" \
        "av>=11,<14" \
        "stable-ts>=2.17" \
    && rm -rf /tmp/fake-triton

COPY domain domain
COPY door door
COPY ledger ledger
COPY rail rail
COPY workshop workshop

EXPOSE 8000
CMD ["uvicorn", "door.main:app", "--host", "0.0.0.0", "--port", "8000"]
