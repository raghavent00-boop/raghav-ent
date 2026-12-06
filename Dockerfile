# Render builds this: the website first, then the Python server that serves it and the data.
FROM node:22-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /app/frontend/dist /app/frontend/dist
# Render sets PORT, and DATABASE_URL (Supabase) and SETUP_CODE from the service's Environment. Without
# DATABASE_URL the app would keep its data inside the container, which Render wipes on every restart.
CMD ["sh", "-c", "[ -n \"$DATABASE_URL\" ] || { echo 'Set DATABASE_URL (Supabase Session pooler) in Render: Environment'; exit 1; }; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
