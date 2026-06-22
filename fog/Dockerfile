FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY propagator/ /app/
COPY fog/ /app/
CMD ["python", "/app/fog_gateway.py"]
