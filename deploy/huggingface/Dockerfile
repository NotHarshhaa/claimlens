# The public demo as a Hugging Face Space. Builds from the GitHub repository, so the Space itself holds only this file and README.md.
FROM alpine/git AS source
ARG CLAIMLENS_REPO=https://github.com/NotHarshhaa/claimlens
# A branch, or better a full commit id: then a rebuild gives the same app.
ARG CLAIMLENS_REF=master
WORKDIR /src
RUN git init -q && git fetch -q --depth 1 "$CLAIMLENS_REPO" "$CLAIMLENS_REF" && git checkout -q FETCH_HEAD && git rev-parse HEAD

FROM node:22-slim AS web
WORKDIR /web
COPY --from=source /src/web/package.json /src/web/package-lock.json ./
RUN npm ci
COPY --from=source /src/web ./
RUN npm run build

FROM python:3.12-slim
RUN useradd -m -u 1000 user
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 \
    AI_MODE=openai OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/ OPENAI_MODEL=gemini-3.5-flash-lite \
    AI_DAILY_CALLS=300 DEMO_RESET_HOURS=24
COPY --from=source /src/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=source /src/app ./app
COPY --from=source /src/knowledge ./knowledge
COPY --from=source /src/scripts/public_demo.py ./scripts/public_demo.py
COPY --from=web /web/dist ./web/dist
USER user
EXPOSE 7860
CMD ["python", "scripts/public_demo.py"]
