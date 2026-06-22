"""
otel-mqtt: propagador W3C Trace Context sobre MQTT 5.0 User Properties.

A contribuição central da proposta. O OpenTelemetry padrão usa
TraceContextTextMapPropagator com um carrier dict[str, str] que normalmente
mapeia para headers HTTP. MQTT 5.0 introduziu User Properties — uma lista de
pares (chave, valor) — que serve como carrier equivalente.

Este módulo fornece:
  - MqttCarrier: adapta a lista de User Properties do paho-mqtt 2.x para a
    interface getter/setter esperada pelo OTel.
  - inject(ctx, properties): serializa o span atual em traceparent/tracestate.
  - extract(properties): recupera o contexto pai a partir das User Properties.

O formato no fio é o W3C Trace Context padrão, então qualquer consumidor OTel
compatível interopera sem acoplamento ao vendor.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from opentelemetry import propagate
from opentelemetry.context import Context
from opentelemetry.propagators.textmap import (
    CarrierT,
    Getter,
    Setter,
    default_getter,
    default_setter,
)
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)

# User Properties chega do paho como List[Tuple[str, str]].
UserProperties = List[Tuple[str, str]]


class MqttUserPropertiesGetter(Getter):
    """Lê valores de uma lista de User Properties MQTT 5.0."""

    def get(self, carrier: UserProperties, key: str) -> Optional[List[str]]:
        if carrier is None:
            return None
        # User Properties podem repetir a mesma chave; coletamos todas.
        values = [v for (k, v) in carrier if k.lower() == key.lower()]
        return values or None

    def keys(self, carrier: UserProperties) -> List[str]:
        if carrier is None:
            return []
        return [k for (k, _) in carrier]


class MqttUserPropertiesSetter(Setter):
    """Escreve valores em uma lista mutável de User Properties MQTT 5.0."""

    def set(self, carrier: UserProperties, key: str, value: str) -> None:
        if carrier is None:
            return
        # Remove chave anterior (idempotência) e adiciona a nova.
        carrier[:] = [(k, v) for (k, v) in carrier if k.lower() != key.lower()]
        carrier.append((key, value))


_getter = MqttUserPropertiesGetter()
_setter = MqttUserPropertiesSetter()
_propagator = TraceContextTextMapPropagator()


def inject(
    properties: Optional[UserProperties] = None,
    context: Optional[Context] = None,
) -> UserProperties:
    """
    Serializa o span ativo (ou o do `context` dado) em User Properties.

    Retorna a lista de User Properties pronta para anexar ao
    paho.mqtt.properties.Properties de um PUBLISH MQTT 5.0.
    """
    if properties is None:
        properties = []
    _propagator.inject(properties, context=context, setter=_setter)
    return properties


def extract(
    properties: Optional[UserProperties],
    context: Optional[Context] = None,
) -> Context:
    """
    Recupera o contexto pai a partir das User Properties recebidas.

    Use o Context retornado ao abrir o span filho:
        ctx = extract(msg.properties.UserProperty)
        with tracer.start_as_current_span("fog.process", context=ctx):
            ...
    """
    return _propagator.extract(
        properties or [], context=context, getter=_getter
    )


# Campos que este propagador manipula (útil para testes)
FIELDS = _propagator.fields


def has_valid_context(properties: Optional[UserProperties]) -> bool:
    """
    True se as User Properties carregam um trace context válido e extraível.

    Use para decidir, antes de abrir o span filho, se a mensagem está
    devidamente encadeada ou se vai gerar um span órfão (raiz inesperada).
    """
    from opentelemetry import trace as _trace

    ctx = extract(properties)
    span_ctx = _trace.get_current_span(ctx).get_span_context()
    return span_ctx.is_valid


def start_linked_span(
    tracer,
    name: str,
    properties: Optional[UserProperties],
):
    """
    Abre um span tratando o caso de contexto ausente/inválido (órfão).

    Comportamento:
      - Contexto válido: abre span filho normal sob o pai extraído.
      - Contexto inválido (órfão): abre um span raiz novo, mas o MARCA com
        o atributo `trace.orphan=True` e `trace.orphan.reason`, de modo que
        órfãos sejam contabilizáveis no Jaeger em vez de se confundirem com
        raízes legítimas. Isso atende ao "tratamento de spans órfãos" do plano.

    Retorna o context manager do span (use com `with`).
    """
    if has_valid_context(properties):
        ctx = extract(properties)
        return tracer.start_as_current_span(name, context=ctx)

    # Órfão: sem pai recuperável, abre raiz marcada.
    cm = tracer.start_as_current_span(name)
    return _OrphanMarker(cm)


class _OrphanMarker:
    """Wrapper que marca o span como órfão ao entrar no contexto."""

    def __init__(self, cm):
        self._cm = cm

    def __enter__(self):
        span = self._cm.__enter__()
        span.set_attribute("trace.orphan", True)
        span.set_attribute("trace.orphan.reason", "missing_or_invalid_context")
        return span

    def __exit__(self, *exc):
        return self._cm.__exit__(*exc)
