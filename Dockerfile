FROM python:3.12.7-slim-bookworm
WORKDIR /workspace
COPY app ./app
COPY fixtures ./fixtures
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python3", "-m", "app.migrate", "--help"]
