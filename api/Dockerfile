# Build context is the boost-validator repository root (the schema/ copy lives there):
#   docker build -f api/Dockerfile -t boost-validate .
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 BOOST_SCHEMA_DIR=/app/schema
WORKDIR /app
COPY api/pyproject.toml api/README.md ./api/
COPY api/boost_validate ./api/boost_validate
RUN pip install --no-cache-dir ./api
COPY schema ./schema
EXPOSE 8080
CMD ["sh", "-c", "uvicorn boost_validate.app:app --host 0.0.0.0 --port ${PORT}"]
