FROM python:3.12-alpine
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apk add --no-cache gcc musl-dev libffi-dev openssl-dev postgresql-dev
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /app/logs && adduser -D -H appuser && chown -R appuser:appuser /app
USER appuser
CMD ["python", "bot.py"]
