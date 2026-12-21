FROM python:3.12.10-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/kontur
COPY backend/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock && useradd --uid 10001 --create-home app && mkdir -p /data && chown app:app /data
COPY --chown=app:app backend/kontur ./kontur
COPY --chown=app:app backend/pyproject.toml ./pyproject.toml
COPY --chown=app:app backend/alembic ./alembic
COPY --chown=app:app backend/alembic.ini ./alembic.ini
COPY --chown=app:app financial_engine/*.py ./financial_engine/
COPY --chown=app:app docs/architecture/AGENT_REGISTRY.json ./agent_registry.json
COPY --chown=app:app docs/model/MODEL_MANIFEST.json docs/model/PARAMETER_REGISTRY.json docs/model/INPUT_POLICY.json docs/model/FORMULA_CATALOG.json docs/model/METRIC_REGISTRY.json financial_engine/contract_hashes.json ./agent_contract/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "kontur.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM runtime AS test
USER root
COPY backend/requirements-test.lock ./
RUN pip install --no-cache-dir -r requirements-test.lock
USER 10001:10001
COPY --chown=app:app backend/tests ./tests
ENV PYTHONPATH=/srv/kontur:/srv/kontur/tests

FROM runtime AS production
