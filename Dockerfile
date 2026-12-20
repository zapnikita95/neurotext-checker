FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pyproject.toml README.md requirements-cloud.txt ./
COPY neurotext_checker ./neurotext_checker
RUN pip install --no-cache-dir . -r requirements-cloud.txt
CMD ["python", "-m", "neurotext_checker.cloud"]
