# If you add a COPY of new files, add them to IMAGE_FILES in .github/workflows/ci.yml
# too, or changes to them won't trigger an image build.
FROM python:3.13-slim AS build
# Compilers for packages without ARM wheels: RPi.GPIO everywhere, cffi on 32-bit ARM.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev libffi-dev \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /app/venv
ENV PATH="/app/venv/bin:$PATH"
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r /app/requirements.txt

FROM python:3.13-slim
# Links the GHCR package to the repo so the workflow's GITHUB_TOKEN can push to it.
LABEL org.opencontainers.image.source="https://github.com/truncj/thermos"
WORKDIR /app
COPY --from=build /app/venv /app/venv
ENV PATH="/app/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
COPY *.py ./
CMD ["python", "main.py"]
