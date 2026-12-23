FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY streamlit_app.py ./
COPY .streamlit ./.streamlit
COPY scripts ./scripts
COPY knowledge ./knowledge
COPY --from=web /web/dist ./web/dist
RUN useradd -m claimlens && mkdir -p /data/files && chown -R claimlens /data
USER claimlens
EXPOSE 8000 8501
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
