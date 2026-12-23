FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1

COPY src/ ./src/
COPY samples/ ./samples/
COPY tests/ ./tests/

EXPOSE 8090

CMD ["python", "-m", "ai_log_analyzer.api"]
