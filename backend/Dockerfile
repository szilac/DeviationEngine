# Deviation Engine Backend Dockerfile
# Python FastAPI application with SQLite database

FROM python:3.12-slim

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.lock .

# Install the locked Python dependencies (exact versions; test tools are not needed here)
RUN pip install --no-cache-dir -r requirements.lock

# Copy application code
COPY app/ ./app/

# Shipped resources (historical sources, example scenarios); user data lives in the /app/data volume
COPY resources/ ./resources/

# Create directories for persistent data if they don't exist
RUN mkdir -p /app/data/audio

# Environment variables with defaults
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
