FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN addgroup --system bb && adduser --system --ingroup bb --home /home/bb bb

COPY pyproject.toml README.md /app/
COPY src /app/src

RUN pip install --no-cache-dir '.[bot]'

USER bb

ENTRYPOINT ["bb"]
CMD ["--help"]
