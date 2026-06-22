"""
Verifica a reconstrução causal no Jaeger.

Após subir o compose e deixar rodar alguns segundos, consulta a API HTTP do
Jaeger e valida que existem traces com a hierarquia esperada
edge.collect -> fog.process -> cloud.ingest sob o mesmo trace_id.

Uso:
    python scripts/check_jaeger.py
"""
from __future__ import annotations

import json
import sys
import urllib.request

JAEGER = "http://localhost:16686"


def fetch(url: str):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode())


def main():
    # Traces do serviço cloud (toda cadeia completa passa por ele)
    url = f"{JAEGER}/api/traces?service=cloud-consumer&limit=20"
    try:
        data = fetch(url)
    except Exception as e:
        print(f"FALHA ao consultar Jaeger em {JAEGER}: {e}")
        print("A stack esta no ar? Rode 'make up' e aguarde ~15s.")
        sys.exit(1)

    traces = data.get("data", [])
    if not traces:
        print("Nenhum trace encontrado ainda. Aguarde o edge publicar e tente de novo.")
        sys.exit(1)

    ok = 0
    orphans = 0
    marked_orphans = 0
    depths = []
    for tr in traces:
        spans = tr["spans"]
        names = {s["operationName"] for s in spans}
        # Conta spans sem pai dentro do trace (alem do raiz esperado)
        span_ids = {s["spanID"] for s in spans}
        roots = [
            s for s in spans
            if not any(
                ref["refType"] == "CHILD_OF" and ref["spanID"] in span_ids
                for ref in s.get("references", [])
            )
        ]
        orphans += max(0, len(roots) - 1)
        # Órfãos marcados explicitamente pelo propagador (trace.orphan=true)
        for s in spans:
            for tag in s.get("tags", []):
                if tag.get("key") == "trace.orphan" and tag.get("value") in (True, "true"):
                    marked_orphans += 1
        depths.append(len(spans))
        expected = {"edge.collect", "fog.process", "cloud.ingest"}
        if expected.issubset(names):
            ok += 1

    total = len(traces)
    pct = 100.0 * ok / total if total else 0
    avg_depth = sum(depths) / len(depths) if depths else 0

    print(f"Traces analisados: {total}")
    print(f"Com arvore completa edge->fog->cloud: {ok} ({pct:.1f}%)")
    print(f"Profundidade media (spans/trace): {avg_depth:.2f}")
    print(f"Spans orfaos (estruturais): {orphans}")
    print(f"Spans orfaos (marcados trace.orphan=true): {marked_orphans}")
    print()
    print(f"Hipotese(100% reconstruidos, sem perdas): "
          f"{'PASS' if pct == 100 and orphans == 0 else 'PARCIAL/FAIL'}")


if __name__ == "__main__":
    main()
