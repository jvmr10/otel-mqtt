"""
Teste de integração do caminho de fio MQTT 5.0 (sem broker).

O test_propagator.py valida a lógica de contexto. Este teste vai um nível
abaixo: confirma que as User Properties produzidas por inject() sobrevivem
à codificação/decodificação real do pacote PUBLISH do paho-mqtt 2.x — ou
seja, que o traceparent realmente trafega no formato de fio do MQTT 5.0,
não só na nossa estrutura em memória.

Estratégia: serializar um PUBLISH com as User Properties via o codec do
paho e desserializar de volta, comparando o traceparent antes/depois.
"""
import sys

sys.path.insert(0, "propagator")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties

from mqtt_propagator import inject, extract

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer("wire-test")


def test_wire_roundtrip():
    # Produz User Properties a partir de um span real.
    with tracer.start_as_current_span("edge.collect"):
        up = inject([])

    # Monta o objeto Properties do PUBLISH (MQTT 5.0) como o edge faria.
    props = Properties(PacketTypes.PUBLISH)
    props.UserProperty = up

    # Serializa pelo codec de fio do paho.
    packed = props.pack()
    assert packed, "pack() retornou vazio"

    # Desserializa de volta.
    decoded = Properties(PacketTypes.PUBLISH)
    decoded.unpack(packed)

    # As User Properties decodificadas devem reconstruir o mesmo contexto.
    up_decoded = decoded.UserProperty
    assert up_decoded, "User Properties perdidas na (de)serializacao"

    tp_in = dict(up)["traceparent"]
    tp_out = dict(up_decoded)["traceparent"]
    assert tp_in == tp_out, f"traceparent alterado no fio: {tp_in} != {tp_out}"

    # E o extract sobre o que veio do fio deve produzir contexto valido.
    ctx = extract(up_decoded)
    span = trace.get_current_span(ctx)
    assert span.get_span_context().is_valid, "contexto invalido apos fio"

    print("OK User Properties sobrevivem ao codec de fio MQTT 5.0 do paho")
    print(f"   traceparent no fio: {tp_out}")
    print(f"   bytes do bloco de properties: {len(packed)}")


if __name__ == "__main__":
    test_wire_roundtrip()
    print("\nTESTE DE FIO PASSOU")
