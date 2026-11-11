#!/usr/bin/env bash
# Build and deploy the test validator to Cloud Run (project arbos-484419).
# One-time: gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
#           (plus roles/secretmanager.secretAccessor on the secret and roles/artifactregistry.writer + roles/logging.logWriter
#           on the project for the compute default service account, which Cloud Build and Cloud Run both run as)
#           gcloud artifacts repositories create boost --repository-format=docker --location=us-central1
#           printf '%s' "$(openssl rand -hex 32)" | gcloud secrets create boost-validate-tokens --data-file=-
# Tokens: the secret holds a comma-separated list; add one per calling environment with
#           gcloud secrets versions add boost-validate-tokens --data-file=-
set -euo pipefail
PROJECT=arbos-484419
REGION=us-central1
SERVICE=boost-validate-test
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/boost/boost-validate:$(git rev-parse --short HEAD)"

gcloud builds submit --project "$PROJECT" --config api/cloudbuild.yaml --substitutions "_IMAGE=${IMAGE}" .
gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
  --allow-unauthenticated --min-instances 0 --max-instances 2 --memory 512Mi --cpu 1 \
  --set-env-vars "BOOST_SCHEMA_VERSION=3.4.2" \
  --set-secrets "VALIDATE_TOKENS=boost-validate-tokens:latest"
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)'
