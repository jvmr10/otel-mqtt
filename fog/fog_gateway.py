"""
Fog: intermediário. Assina o tópico do edge, extrai o trace context das
User Properties, abre o span filho `fog.process`, pré-processa (agrega/filtra)
e republica para a camada cloud preservando o trace_id.
"""
from __future__ import annotations

import json
import os

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from mqtt_propagator import extract, inject, start_linked_span
from telemetry import init_tracing

BROKER = os.getenv("MQTT_BROKER", "mosquitto")
PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC_IN = os.getenv("MQTT_TOPIC_IN", "vitalsense/edge")
TOPIC_OUT = os.getenv("MQTT_TOPIC_OUT", "vitalsense/fog")
QOS = int(os.getenv("MQTT_QOS", "1"))

tracer = init_tracing("fog-gateway")


def on_message(client: mqtt.Client, userdata, msg: mqtt.MQTTMessage) -> None:
    user_props = []
    if msg.properties and hasattr(msg.properties, "UserProperty"):
        user_props = msg.properties.UserProperty or []

    # Extrai o contexto pai vindo do edge. Se ausente/inválido (perda, QoS 0),
    # start_linked_span abre uma raiz marcada como órfã em vez de raiz silenciosa.
    with start_linked_span(tracer, "fog.process", user_props) as span:
        reading = json.loads(msg.payload.decode())
        span.set_attribute("sensor.id", reading.get("sensor_id", "?"))
        span.set_attribute("mqtt.topic.in", TOPIC_IN)
        span.set_attribute("mqtt.topic.out", TOPIC_OUT)

        # Pré-processamento (marca leituras anômalas)
        hr = reading.get("heart_rate", 0)
        reading["alert"] = hr < 60 or hr > 100
        span.set_attribute("fog.alert", reading["alert"])

        # Reinjeta o contexto (agora com o span do fog como ativo) e republica
        out_props = Properties(PacketTypes.PUBLISH)
        out_props.UserProperty = inject([])
        client.publish(
            TOPIC_OUT,
            payload=json.dumps(reading),
            qos=QOS,
            properties=out_props,
        )


def main() -> None:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv5,
        client_id="fog-gateway",
    )
    client.on_message = on_message
    client.connect(BROKER, PORT, keepalive=60)
    client.subscribe(TOPIC_IN, qos=QOS)
    print(f"[fog] {TOPIC_IN} -> {TOPIC_OUT} (QoS {QOS})", flush=True)
    client.loop_forever()


if __name__ == "__main__":
    main()
