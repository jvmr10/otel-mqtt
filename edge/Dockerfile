FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY propagator/ /app/
COPY edge/ /app/
CMD ["python", "/app/edge_producer.py"]
