FROM python:3.12-slim
WORKDIR /workspace
COPY app ./app
COPY instruction.md ./instruction.md
COPY README.md ./README.md
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."]
