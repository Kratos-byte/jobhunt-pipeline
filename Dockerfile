FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run continuously 24/7 on the configured interval_minutes
CMD ["python3", "-m", "jobhunt", "--config", "config.json", "daemon"]
