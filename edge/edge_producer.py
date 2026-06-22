"""
Edge: produtor. Simula um sensor que lê um sinal vital,
abre o span raiz `edge.collect`, injeta o trace context nas User Properties
e publica via MQTT 5.0.
"""
from __future__ import annotations

import json
import os
import random
import time

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from mqtt_propagator import inject
from telemetry import init_tracing

BROKER = os.getenv("MQTT_BROKER", "mosquitto")
PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC = os.getenv("MQTT_TOPIC", "vitalsense/edge")
QOS = int(os.getenv("MQTT_QOS", "1"))
RATE_HZ = float(os.getenv("RATE_HZ", "1"))
SENSOR_ID = os.getenv("SENSOR_ID", "sensor-01")

tracer = init_tracing("edge-producer")


def build_client() -> mqtt.Client:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv5,
        client_id=f"edge-{SENSOR_ID}",
    )
    client.connect(BROKER, PORT, keepalive=60)
    client.loop_start()
    return client


def read_sensor() -> dict:
    return {
        "sensor_id": SENSOR_ID,
        "heart_rate": random.randint(55, 110),
        "spo2": random.randint(94, 100),
        "ts": time.time(),
    }


def publish_reading(client: mqtt.Client) -> None:
    with tracer.start_as_current_span("edge.collect") as span:
        reading = read_sensor()
        span.set_attribute("sensor.id", reading["sensor_id"])
        span.set_attribute("sensor.heart_rate", reading["heart_rate"])
        span.set_attribute("mqtt.topic", TOPIC)
        span.set_attribute("mqtt.qos", QOS)

        # Injeta o trace context atual nas User Properties MQTT 5.0.
        props = Properties(PacketTypes.PUBLISH)
        props.UserProperty = inject([])

        client.publish(
            TOPIC,
            payload=json.dumps(reading),
            qos=QOS,
            properties=props,
        )


def main() -> None:
    client = build_client()
    interval = 1.0 / RATE_HZ if RATE_HZ > 0 else 1.0
    print(f"[edge] publicando em {TOPIC} @ {RATE_HZ} Hz (QoS {QOS})", flush=True)
    try:
        while True:
            publish_reading(client)
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
