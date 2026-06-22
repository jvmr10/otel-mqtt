"""
Cloud: consumidor. Assina o tópico do fog, extrai o trace context, abre o
span folha `cloud.ingest`, "persiste" o dado (aqui, log) e fecha o trace.
Os spans são exportados via OTel Collector ao Jaeger.
"""
from __future__ import annotations

import json
import os

import paho.mqtt.client as mqtt

from mqtt_propagator import extract, start_linked_span
from telemetry import init_tracing

BROKER = os.getenv("MQTT_BROKER", "mosquitto")
PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC_IN = os.getenv("MQTT_TOPIC_IN", "vitalsense/fog")
QOS = int(os.getenv("MQTT_QOS", "1"))

tracer = init_tracing("cloud-consumer")


def on_message(client: mqtt.Client, userdata, msg: mqtt.MQTTMessage) -> None:
    user_props = []
    if msg.properties and hasattr(msg.properties, "UserProperty"):
        user_props = msg.properties.UserProperty or []

    with start_linked_span(tracer, "cloud.ingest", user_props) as span:
        reading = json.loads(msg.payload.decode())
        span.set_attribute("sensor.id", reading.get("sensor_id", "?"))
        span.set_attribute("cloud.alert", reading.get("alert", False))
        span.set_attribute("mqtt.topic.in", TOPIC_IN)
        # Persistência simulada.
        print(
            f"[cloud] persistido sensor={reading.get('sensor_id')} "
            f"hr={reading.get('heart_rate')} alert={reading.get('alert')}",
            flush=True,
        )


def main() -> None:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv5,
        client_id="cloud-consumer",
    )
    client.on_message = on_message
    client.connect(BROKER, PORT, keepalive=60)
    client.subscribe(TOPIC_IN, qos=QOS)
    print(f"[cloud] consumindo {TOPIC_IN} (QoS {QOS})", flush=True)
    client.loop_forever()


if __name__ == "__main__":
    main()
