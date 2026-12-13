# Linux/amd64, CPython 3.13 on Amazon Linux 2023.
FROM public.ecr.aws/lambda/python:3.13-x86_64@sha256:d6b7861ea052425f39fba0b227c12916669899038643731802f278c604e964e3 AS dependencies
COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:d6be4539ed178df7972a67a8a5244b9663974ba9d83f0a9fab0619a585fd42d8 /uv /usr/local/bin/uv
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv export --locked --no-dev --no-emit-project -o requirements.txt && \
    uv pip install --no-cache --target /package --require-hashes --only-binary :all: -r requirements.txt
COPY dist/*.whl ./
RUN uv pip install --no-cache --target /package --no-deps ./*.whl

FROM public.ecr.aws/lambda/python:3.13-x86_64@sha256:d6b7861ea052425f39fba0b227c12916669899038643731802f278c604e964e3
# Apply RPM security fixes from an immutable Amazon Linux repository snapshot.
RUN dnf --releasever=2023.12.20261211 -y upgrade && dnf clean all
COPY --from=dependencies /package/ ${LAMBDA_TASK_ROOT}/
CMD ["odin_mcp.hosted.handler"]
