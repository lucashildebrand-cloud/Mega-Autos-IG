FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-liberation && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=8000 DATA_DIR=/data
CMD gunicorn -w 1 --threads 4 --timeout 240 -b 0.0.0.0:$PORT app:app
