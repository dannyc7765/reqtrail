# One image for the three Lambda functions; each sets its own command.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM public.ecr.aws/lambda/python:3.12
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --no-emit-project --quiet -o /tmp/requirements.txt \
    && uv pip install --system --no-cache --compile-bytecode --target "${LAMBDA_TASK_ROOT}" -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt /usr/local/bin/uv
COPY src/reqtrail ./reqtrail
COPY dbt ./dbt
ENV REQTRAIL_DBT_DIR=/var/task/dbt PYTHONPATH=/var/task HOME=/tmp PYTHONDONTWRITEBYTECODE=1
CMD ["reqtrail.handlers.api_handler"]
