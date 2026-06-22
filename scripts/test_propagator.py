"""
Testa o propagador OTel-MQTT sem broker: simula a passagem das User Properties
do edge -> fog -> cloud e verifica que trace_id se preserva e a hierarquia
pai->filho->neto se reconstrói corretamente.
"""
import sys

sys.path.insert(0, "propagator")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from mqtt_propagator import inject, extract, FIELDS

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer("test")


def span_ids(span):
    c = span.get_span_context()
    return format(c.trace_id, "032x"), format(c.span_id, "016x")


def test_roundtrip_hierarchy():
    # EDGE: span raiz, injeta nas User Properties.
    with tracer.start_as_current_span("edge.collect") as edge_span:
        edge_trace, edge_span_id = span_ids(edge_span)
        props_edge = inject([])

    # Verifica que traceparent foi escrito.
    keys = [k for (k, _) in props_edge]
    assert "traceparent" in keys, f"traceparent ausente em {keys}"

    # FOG: extrai contexto do edge, abre filho.
    ctx_fog = extract(props_edge)
    with tracer.start_as_current_span("fog.process", context=ctx_fog) as fog_span:
        fog_trace, fog_span_id = span_ids(fog_span)
        parent = fog_span.parent
        assert parent is not None, "fog sem pai"
        assert fog_trace == edge_trace, "trace_id quebrou edge->fog"
        assert format(parent.span_id, "016x") == edge_span_id, \
            "parent_id do fog != span_id do edge"
        props_fog = inject([])

    # CLOUD: extrai contexto do fog, abre neto.
    ctx_cloud = extract(props_fog)
    with tracer.start_as_current_span("cloud.ingest", context=ctx_cloud) as cloud_span:
        cloud_trace, _ = span_ids(cloud_span)
        cparent = cloud_span.parent
        assert cparent is not None, "cloud sem pai"
        assert cloud_trace == edge_trace, "trace_id quebrou fog->cloud"
        assert format(cparent.span_id, "016x") == fog_span_id, \
            "parent_id do cloud != span_id do fog"

    print(f"OK trace_id unico preservado nas 3 camadas: {edge_trace}")
    print(f"   edge.span_id  = {edge_span_id}")
    print(f"   fog.span_id   = {fog_span_id} (parent=edge)")
    print(f"   cloud.parent  = {format(cparent.span_id,'016x')} (=fog)")


def test_idempotent_inject():
    # Injetar duas vezes não deve duplicar a chave traceparent.
    with tracer.start_as_current_span("x"):
        props = inject([])
        props = inject(props)
    tp = [k for (k, _) in props if k == "traceparent"]
    assert len(tp) == 1, f"traceparent duplicado: {len(tp)}"
    print("OK inject idempotente (sem duplicar traceparent)")


def test_extract_empty_is_safe():
    ctx = extract([])
    span = trace.get_current_span(ctx)
    assert not span.get_span_context().is_valid, "contexto vazio deveria ser invalido"
    print("OK extract([]) seguro (contexto invalido, sem crash)")


def test_orphan_handling():
    from mqtt_propagator import start_linked_span, has_valid_context

    # Mensagem sem contexto -> deve ser tratada como órfã, mas com span válido.
    assert not has_valid_context([]), "[] deveria ser invalido"
    assert not has_valid_context([("foo", "bar")]), "sem traceparent = invalido"

    captured = {}
    with start_linked_span(tracer, "fog.process", []) as span:
        captured["orphan"] = span.attributes.get("trace.orphan")
        captured["reason"] = span.attributes.get("trace.orphan.reason")
    assert captured["orphan"] is True, "span orfao nao foi marcado"
    assert captured["reason"] == "missing_or_invalid_context"

    # Mensagem COM contexto -> span filho normal, sem marca de órfão.
    with tracer.start_as_current_span("edge.collect"):
        props = inject([])
    assert has_valid_context(props), "contexto valido nao reconhecido"
    with start_linked_span(tracer, "fog.process", props) as span:
        assert span.attributes.get("trace.orphan") is None, \
            "span legitimo marcado como orfao por engano"
        assert span.parent is not None, "span filho sem pai"
    print("OK tratamento de orfaos: marcados quando sem contexto, normais quando com")


if __name__ == "__main__":
    print("FIELDS do propagador:", FIELDS)
    test_roundtrip_hierarchy()
    test_idempotent_inject()
    test_extract_empty_is_safe()
    test_orphan_handling()
    print("\nTODOS OS TESTES PASSARAM")
