FROM python:3.10-slim

# HuggingFace Spaces runs as UID 1000
RUN useradd -m -u 1000 user

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    fonts-dejavu-core \
    libreoffice \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files
COPY --chown=user:user . .

# Create data directories with correct permissions
RUN mkdir -p data/raw data/db data/logs data/metadata data/text \
    && chown -R user:user data/

USER user

EXPOSE 7860

CMD ["python", "main.py"]
