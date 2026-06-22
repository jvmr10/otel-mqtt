"""
Gerador de carga sintética para os experimentos de overhead e
robustez. Publica a taxas controladas e por uma duração fixa.

Uso:
    python load_gen.py --rate 100 --duration 30 --qos 1

Pensado para rodar dentro da rede do compose (broker=mosquitto) ou
localmente (broker=localhost com a porta 1883 publicada).
"""
from __future__ import annotations

import argparse
import json
import os
import time

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "/app")  # quando dentro do container
# fora do container, os módulos vivem em ../propagator
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "propagator"))

from mqtt_propagator import inject
from telemetry import init_tracing

from opentelemetry import trace


def run(rate: float, duration: float, qos: int, broker: str, port: int,
        traced: bool) -> dict:
    topic = "vitalsense/edge"
    tracer = init_tracing("load-gen") if traced else None

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv5,
        client_id="load-gen",
    )
    client.connect(broker, port, keepalive=60)
    client.loop_start()

    interval = 1.0 / rate if rate > 0 else 0
    deadline = time.time() + duration
    sent = 0
    payload = json.dumps({"sensor_id": "load", "heart_rate": 72, "spo2": 98})

    while time.time() < deadline:
        t0 = time.perf_counter()
        if traced:
            with tracer.start_as_current_span("edge.collect"):
                props = Properties(PacketTypes.PUBLISH)
                props.UserProperty = inject([])
                client.publish(topic, payload, qos=qos, properties=props)
        else:
            client.publish(topic, payload, qos=qos)
        sent += 1
        # pacing
        elapsed = time.perf_counter() - t0
        sleep = interval - elapsed
        if sleep > 0:
            time.sleep(sleep)

    client.loop_stop()
    client.disconnect()
    return {"sent": sent, "rate": rate, "qos": qos, "traced": traced}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=100)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--qos", type=int, default=1)
    ap.add_argument("--broker", default=os.getenv("MQTT_BROKER", "localhost"))
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--no-trace", action="store_true",
                    help="baseline sem instrumentação")
    args = ap.parse_args()
    result = run(args.rate, args.duration, args.qos, args.broker, args.port,
                 traced=not args.no_trace)
    print(json.dumps(result))
