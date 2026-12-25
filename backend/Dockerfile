FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for PostGIS, Shapely and OpenStreetMap files
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    libgeos-dev \
    osmium-tool \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Not root, so a flaw in the server does not hand over the whole container
RUN useradd --create-home --uid 1000 cairn
USER cairn

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
