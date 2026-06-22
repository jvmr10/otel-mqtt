#!/usr/bin/env python3
"""
Runner dos experimentos (overhead e robustez).

Orquestra a matriz de cenários exigida pelos slides:
  - taxas: 10, 100, 1000 msg/s
  - QoS: 0 e 1
  - perda de rede: 0%, 1%, 5% (via tc/netem no broker)
Cada combinação roda N vezes (default 5, atendendo "5+ execuções") e os
resultados são agregados com média e desvio-padrão, salvos em CSV pronto
para virar gráfico na apresentação.

REQUER a stack no ar (`make up`) e Docker disponível, pois injeta perdas no
container do broker e lê os traces resultantes do Jaeger.

Uso:
    python scripts/run_experiments.py
    python scripts/run_experiments.py --repeats 5 --duration 20
    python scripts/run_experiments.py --quick   # matriz reduzida p/ ensaio
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
import urllib.request

JAEGER = "http://localhost:16686"
BROKER_CONTAINER = "mosquitto"
NETEM_IFACE = "eth0"


def sh(cmd: list[str], check: bool = True) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} falhou: {r.stderr.strip()}")
    return r.stdout.strip()


def set_loss(pct: float) -> None:
    """Aplica perda de pacote no broker via tc/netem (idempotente)."""
    # remove qualquer qdisc anterior (ignora erro se não existir)
    subprocess.run(
        ["docker", "exec", BROKER_CONTAINER, "tc", "qdisc", "del",
         "dev", NETEM_IFACE, "root"],
        capture_output=True, text=True,
    )
    if pct > 0:
        sh(["docker", "exec", BROKER_CONTAINER, "tc", "qdisc", "add",
            "dev", NETEM_IFACE, "root", "netem", "loss", f"{pct}%"])


def clear_loss() -> None:
    subprocess.run(
        ["docker", "exec", BROKER_CONTAINER, "tc", "qdisc", "del",
         "dev", NETEM_IFACE, "root"],
        capture_output=True, text=True,
    )


def jaeger_traces(service: str, lookback_s: int, limit: int = 1500) -> list:
    end = int(time.time() * 1_000_000)
    start = end - lookback_s * 1_000_000
    url = (f"{JAEGER}/api/traces?service={service}"
           f"&start={start}&end={end}&limit={limit}")
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode()).get("data", [])


def analyze(traces: list) -> dict:
    """Métricas a partir dos traces coletados na janela."""
    total = len(traces)
    complete = 0
    marked_orphans = 0
    depths = []
    for tr in traces:
        spans = tr["spans"]
        names = {s["operationName"] for s in spans}
        depths.append(len(spans))
        if {"edge.collect", "fog.process", "cloud.ingest"}.issubset(names):
            complete += 1
        for s in spans:
            for tag in s.get("tags", []):
                if tag.get("key") == "trace.orphan" and \
                        tag.get("value") in (True, "true"):
                    marked_orphans += 1
    return {
        "traces": total,
        "complete_pct": (100.0 * complete / total) if total else 0.0,
        "orphan_count": marked_orphans,
        "avg_depth": (sum(depths) / len(depths)) if depths else 0.0,
    }


def run_load(rate: float, duration: float, qos: int) -> int:
    """Dispara load_gen dentro da rede do compose, retorna msgs enviadas."""
    out = sh([
        "docker", "compose", "run", "--rm", "-T",
        "-e", f"MQTT_BROKER={BROKER_CONTAINER}",
        "edge", "python", "/app/load_gen.py",
        "--rate", str(rate), "--duration", str(duration),
        "--qos", str(qos), "--broker", BROKER_CONTAINER,
    ], check=False)
    # a última linha é o JSON do load_gen
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line).get("sent", 0)
            except json.JSONDecodeError:
                pass
    return 0


def one_run(rate, duration, qos, loss) -> dict:
    set_loss(loss)
    time.sleep(1)
    sent = run_load(rate, duration, qos)
    time.sleep(5)  # deixa os spans drenarem para o Jaeger
    traces = jaeger_traces("cloud-consumer", lookback_s=int(duration) + 15)
    m = analyze(traces)
    m.update({"rate": rate, "qos": qos, "loss": loss, "sent": sent})
    return m


def aggregate(runs: list[dict]) -> dict:
    def ms(key):
        vals = [r[key] for r in runs]
        return statistics.mean(vals), (
            statistics.stdev(vals) if len(vals) > 1 else 0.0
        )
    cm, cs = ms("complete_pct")
    om, os_ = ms("orphan_count")
    dm, ds = ms("avg_depth")
    return {
        "complete_pct_mean": round(cm, 2), "complete_pct_std": round(cs, 2),
        "orphan_mean": round(om, 2), "orphan_std": round(os_, 2),
        "depth_mean": round(dm, 2), "depth_std": round(ds, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--duration", type=float, default=20)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()

    if args.quick:
        rates, qoses, losses = [100], [0, 1], [0, 5]
    else:
        rates, qoses, losses = [10, 100, 1000], [0, 1], [0, 1, 5]

    rows = []
    try:
        for rate in rates:
            for qos in qoses:
                for loss in losses:
                    print(f">> rate={rate} qos={qos} loss={loss}% "
                          f"x{args.repeats}", flush=True)
                    runs = []
                    for i in range(args.repeats):
                        r = one_run(rate, args.duration, qos, loss)
                        print(f"   run {i+1}: {r['complete_pct']:.1f}% completos, "
                              f"{r['orphan_count']} orfaos, {r['traces']} traces",
                              flush=True)
                        runs.append(r)
                    agg = aggregate(runs)
                    agg.update({"rate": rate, "qos": qos, "loss": loss})
                    rows.append(agg)
    finally:
        clear_loss()

    # CSV
    cols = ["rate", "qos", "loss", "complete_pct_mean", "complete_pct_std",
            "orphan_mean", "orphan_std", "depth_mean", "depth_std"]
    path = "scripts/experiment_results.csv"
    with open(path, "w") as f:
        f.write(",".join(cols) + "\n")
        for row in rows:
            f.write(",".join(str(row[c]) for c in cols) + "\n")
    print(f"\nResultados salvos em {path}")
    print("Colunas:", ", ".join(cols))


if __name__ == "__main__":
    main()
