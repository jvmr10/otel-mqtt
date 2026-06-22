"""
Microbenchmark do overhead introduzido pelo propagador OTel-MQTT (EXP.2).

Mede, isolando o broker e a rede, o custo puro da instrumentação por hop:
  - latência adicional de inject() + extract() por mensagem
  - bytes adicionais no header (User Properties: traceparent + tracestate)

Esses números sustentam a Hipótese do EXP.2 (latência < 5 ms/hop,
overhead de header < 100 bytes). O custo de rede/broker é medido
separadamente no ambiente Docker via load_gen.py.
"""
import statistics
import sys
import time

sys.path.insert(0, "propagator")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from mqtt_propagator import inject, extract

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer("bench")

N = 50_000


def bench_inject_extract():
    lat = []
    header_bytes = 0
    for _ in range(N):
        with tracer.start_as_current_span("edge.collect"):
            t0 = time.perf_counter_ns()
            props = inject([])
            # simula o hop seguinte extraindo o contexto
            extract(props)
            t1 = time.perf_counter_ns()
        lat.append((t1 - t0) / 1e6)  # ms
        if header_bytes == 0:
            header_bytes = sum(len(k) + len(v) for (k, v) in props)
    return lat, header_bytes


def main():
    lat, header_bytes = bench_inject_extract()
    lat.sort()
    p50 = statistics.median(lat)
    p95 = lat[int(0.95 * len(lat))]
    p99 = lat[int(0.99 * len(lat))]
    mean = statistics.mean(lat)

    print(f"Amostras: {N}")
    print(f"Overhead inject+extract por hop:")
    print(f"  media : {mean:.4f} ms")
    print(f"  p50   : {p50:.4f} ms")
    print(f"  p95   : {p95:.4f} ms")
    print(f"  p99   : {p99:.4f} ms")
    print(f"Bytes adicionais no header (User Properties): {header_bytes} bytes")
    print()
    print("Hipotese EXP.2 (< 5 ms/hop, < 100 bytes):")
    print(f"  latencia p99 < 5 ms .... {'PASS' if p99 < 5 else 'FAIL'}")
    print(f"  header   < 100 bytes ... {'PASS' if header_bytes < 100 else 'FAIL'}")

    # CSV para reuso na apresentação / gráficos.
    with open("scripts/overhead_results.csv", "w") as f:
        f.write("metric,value_ms\n")
        f.write(f"mean,{mean:.4f}\n")
        f.write(f"p50,{p50:.4f}\n")
        f.write(f"p95,{p95:.4f}\n")
        f.write(f"p99,{p99:.4f}\n")
    print("\nResultados salvos em scripts/overhead_results.csv")


if __name__ == "__main__":
    main()
