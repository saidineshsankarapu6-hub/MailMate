# MailMate — container image for deployment (Render, Railway, etc.)
FROM python:3.12-slim

WORKDIR /app

# Install dependencies first (better build caching).
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy the rest of the project (secrets/.env are excluded via .dockerignore).
COPY . .

ENV PYTHONUNBUFFERED=1

# The host provides $PORT; default to 8000 for local runs.
CMD ["sh", "-c", "cd backend && uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
