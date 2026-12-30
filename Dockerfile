FROM python:3.12.7-slim-bookworm
WORKDIR /workspace
COPY requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY app ./app
COPY db/init ./db/init
COPY fixtures ./fixtures
COPY instruction.md ./instruction.md
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python3", "-m", "app.migrate", "health"]
