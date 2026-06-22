"""
Baseline: caminho de comparação sem MQTT.

Reproduz a mesma cadeia lógica edge -> fog -> cloud, mas comunicando via HTTP
direto, com propagação de trace context pelos cabeçalhos HTTP padrão
(TraceContextTextMapPropagator sobre headers, o caso de uso "nativo" do OTel).

Serve como linha de base contra a qual o overhead do caminho MQTT é medido:
a diferença entre os dois isola o custo do propagador MQTT + broker.

Roda como três processos (ou três threads aqui) num único arquivo para
manter o baseline simples e sem dependência de broker.

Uso:
    python baseline_http.py --rate 100 --duration 30
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import urllib.request

from opentelemetry import trace
from opentelemetry.propagate import inject as http_inject, extract as http_extract

import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "/app")
# fora do container, telemetry.py vive em ../propagator
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "propagator"))
from telemetry import init_tracing

FOG_PORT = int(os.getenv("FOG_PORT", "8081"))
CLOUD_PORT = int(os.getenv("CLOUD_PORT", "8082"))

tracer = init_tracing("baseline-http")


# ---- CLOUD (folha) -------------------------------------------------------
class CloudHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        ctx = http_extract(dict(self.headers))
        with tracer.start_as_current_span("cloud.ingest", context=ctx) as span:
            reading = json.loads(body.decode())
            span.set_attribute("sensor.id", reading.get("sensor_id", "?"))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


# ---- FOG (intermediário) -------------------------------------------------
class FogHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        ctx = http_extract(dict(self.headers))
        with tracer.start_as_current_span("fog.process", context=ctx):
            reading = json.loads(body.decode())
            hr = reading.get("heart_rate", 0)
            reading["alert"] = hr < 60 or hr > 100
            # encaminha pro cloud com headers de trace
            headers = {"Content-Type": "application/json"}
            http_inject(headers)
            req = urllib.request.Request(
                f"http://localhost:{CLOUD_PORT}",
                data=json.dumps(reading).encode(),
                headers=headers,
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def serve(handler, port):
    HTTPServer(("0.0.0.0", port), handler).serve_forever()


# ---- EDGE (produtor) -----------------------------------------------------
def edge_loop(rate: float, duration: float) -> int:
    interval = 1.0 / rate if rate > 0 else 0
    deadline = time.time() + duration
    sent = 0
    while time.time() < deadline:
        t0 = time.perf_counter()
        with tracer.start_as_current_span("edge.collect"):
            reading = {"sensor_id": "baseline", "heart_rate": 72, "spo2": 98}
            headers = {"Content-Type": "application/json"}
            http_inject(headers)
            req = urllib.request.Request(
                f"http://localhost:{FOG_PORT}",
                data=json.dumps(reading).encode(),
                headers=headers,
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:
                pass
        sent += 1
        sleep = interval - (time.perf_counter() - t0)
        if sleep > 0:
            time.sleep(sleep)
    return sent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=100)
    ap.add_argument("--duration", type=float, default=30)
    args = ap.parse_args()

    threading.Thread(target=serve, args=(CloudHandler, CLOUD_PORT), daemon=True).start()
    threading.Thread(target=serve, args=(FogHandler, FOG_PORT), daemon=True).start()
    time.sleep(0.5)  # deixa os servers subirem

    print(f"[baseline] HTTP edge->fog->cloud @ {args.rate} Hz por {args.duration}s",
          flush=True)
    sent = edge_loop(args.rate, args.duration)
    print(json.dumps({"sent": sent, "rate": args.rate, "transport": "http"}))


if __name__ == "__main__":
    main()
