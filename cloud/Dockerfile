FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY propagator/ /app/
COPY cloud/ /app/
CMD ["python", "/app/cloud_consumer.py"]
