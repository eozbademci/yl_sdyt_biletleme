# Build context: repo kökü
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN pip install --no-cache-dir pika==1.3.2

COPY libs/sdyt_common ./sdyt_common
COPY functions/trigger/trigger.py .

CMD ["python", "trigger.py"]
