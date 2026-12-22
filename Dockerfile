FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

# CPU torch/torchvision first. The default torch wheel pulls CUDA libraries this cook does not use.
# The constraint keeps the later install from replacing them.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchvision \
    && pip freeze | grep -E '^(torch|torchvision)==' > /tmp/constraints.txt \
    && mkdir -p /tmp/fake-triton \
    && printf '%s\n' 'from setuptools import setup' 'setup(name="triton", version="3.9.0")' > /tmp/fake-triton/setup.py \
    && pip install --no-cache-dir /tmp/fake-triton \
    && pip install --no-cache-dir -c /tmp/constraints.txt -r requirements.txt \
    && rm -rf /tmp/fake-triton

COPY aigateway aigateway
COPY config config
COPY discovery discovery
COPY domain domain
COPY door door
COPY handoff handoff
COPY ledger ledger
COPY library library
COPY listing listing
COPY local_qwen local_qwen
COPY operator_mcp operator_mcp
COPY query query
COPY rail rail
COPY sync sync
COPY ui ui
COPY upload upload
COPY workshop workshop

EXPOSE 8000
CMD ["uvicorn", "door.main:app", "--host", "0.0.0.0", "--port", "8000"]
