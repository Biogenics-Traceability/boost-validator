# boost-validate

A stateless HTTP service that validates BOOST entity documents against the BOOST JSON Schemas vendored in this repository's `schema/` directory (pinned to a release tag; see the top-level README). Built for the Working Forest Planner integration (CA Board of Forestry Joint Institute grant 9GA25804, Task 4) and usable by any system that writes BOOST records.

## Contract

`POST /validate` with `Authorization: Bearer <token>` and a JSON body keyed by entity name (snake_case, as in `schema/`). Each value is one object or an array of objects.

```json
{
  "geographic_data": { "...": "..." },
  "organization": [ { "...": "..." } ],
  "traceable_unit": { "...": "..." },
  "material": { "...": "..." }
}
```

| Status | Body | Caller's action |
|---|---|---|
| 200 | `{"status": "valid", "errors": []}` | Record accepted. |
| 422 | `{"status": "invalid", "errors": [{"entity", "index", "path", "message", "validator"}, ...]}` | Fix the record. Do not retry unchanged. |
| 401 | `{"status": "unauthorized", "errors": [{"message"}]}` | Token wrong or missing. Alert. Do not retry. |
| 5xx | (any) | Service unavailable. Retry with backoff. |

Every `/validate` response (200 and 422) also carries `"boost_schema"`, the pinned BOOST schema version. A caller may send the version it was built against in the optional `X-BOOST-Schema` request header; if it differs from the pin, the response adds a `"notice"` string. The header is never required and a mismatch never changes the status.

`index` is the array position when the entity was sent as a list, otherwise `null`. `path` is the JSON path inside that object (`<root>` for object-level errors). `validator` is the JSON Schema keyword that failed (`required`, `type`, `enum`, `format`, ...). Unknown entity names, an empty document, a non-object body and malformed JSON all come back as 422 with the reason in `errors`, never as 500.

Open endpoints: `GET /health` (`/healthz` is reserved by the Cloud Run front end and returns Google's 404), `GET /version` (service and schema versions), `GET /entities` (the entity names accepted), `GET /docs` (OpenAPI).

Validation is JSON Schema Draft 7 with format checking, the same check the BOOST repository runs on its own examples in CI. The service holds no data, keeps no state and applies no business rules beyond the schemas.

A known state of the v3.4.2 tag: 16 of its 36 entity examples do not validate against their own schemas (identifier patterns and enum values; fixed upstream after the tag, where all examples pass). `tests/test_validate.py` pins that list so a schema bump shows the change. The payload an integrator should copy is `tests/fixtures/wfp_completion_example.json`, which validates.

## Run locally

```sh
cd api
uv venv && uv pip install -e '.[test]'
VALIDATE_TOKENS=dev .venv/bin/uvicorn boost_validate.app:app --reload --port 8080
.venv/bin/pytest
```

```sh
curl -s -X POST localhost:8080/validate -H 'Authorization: Bearer dev' -H 'Content-Type: application/json' \
  -d "{\"material\": $(cat ../schema/material/material_example.json)}"
```

## Configuration

| Variable | Meaning |
|---|---|
| `VALIDATE_TOKENS` | Comma-separated bearer tokens, one per calling environment. Empty means every request is refused. |
| `BOOST_SCHEMA_DIR` | Schema directory. Default: `../schema` relative to this package (the vendored copy). |
| `BOOST_SCHEMA_VERSION` | Reported by `/version`. Default `3.4.2`; keep it equal to the tag in `scripts/fetch-schema.js`. |
| `PORT` | Listen port in the container (Cloud Run sets it). |

## Deploy

`api/deploy.sh` builds the image with Cloud Build from the repository root (the schema copy must be in the build context) and deploys it to Cloud Run as `boost-validate-test`, reading tokens from the Secret Manager secret `boost-validate-tokens`. The one-time setup commands are in the script header.
