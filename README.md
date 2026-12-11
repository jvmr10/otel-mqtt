# otel-mqtt: Trace Context propagation over MQTT 5.0

A proof of concept for distributed tracing across edge, fog and cloud layers over MQTT, following OpenTelemetry conventions.

## Structure

```
propagator/
  mqtt_propagator.py    # inject/extract over User Properties
  telemetry.py          # TracerProvider + OTLP export to the Collector
edge/edge_producer.py   # root span edge.collect, publishes over MQTT 5.0
fog/fog_gateway.py      # extracts context, child span fog.process, republishes
cloud/cloud_consumer.py # extracts context, leaf span cloud.ingest, persists
collector/              # OpenTelemetry Collector and Mosquitto configs
load/load_gen.py        # synthetic load at controlled rates
load/baseline_http.py   # edge-fog-cloud chain over plain HTTP, no MQTT (baseline)
scripts/
  test_propagator.py    # causal reconstruction + orphan handling
  test_wire.py          # User Properties survive the MQTT 5.0 wire codec
  bench_overhead.py     # inject + extract overhead per hop
  run_experiments.py    # rate x QoS x loss matrix, N repetitions, CSV output
  check_jaeger.py       # validates the trace tree in Jaeger through its API
docker-compose.yml      # edge-fog-cloud topology
```

## Requirements

- Python 3 with the packages in `requirements.txt` (paho-mqtt 2.x, OpenTelemetry API/SDK and the OTLP gRPC exporter)
- Docker and Docker Compose for the full topology

```bash
pip install -r requirements.txt
```

## Running

Core tests and benchmark (no Docker needed):

```bash
make test    # checks causal reconstruction and the MQTT 5.0 wire path
make bench   # measures propagator overhead, writes scripts/overhead_results.csv
```

Full topology (requires Docker):

```bash
make up      # starts Mosquitto, the Collector, Jaeger and the edge/fog/cloud services
# open http://localhost:16686 and search for the "cloud-consumer" service
make traces  # validates causal reconstruction in Jaeger
make down
```

Experiments:

```bash
make experiments         # full rate x QoS x loss matrix
make experiments-quick   # reduced matrix for a quick trial run
```

## Orphan span handling

When a layer receives a message without a valid trace context (the original was lost, QoS 0, a corrupted property), `start_linked_span` opens a new root span but **marks** it with `trace.orphan=true` and `trace.orphan.reason`. Orphans can then be counted in Jaeger (filter by tag) instead of being mistaken for legitimate roots. `run_experiments.py` and `check_jaeger.py` report the number of marked orphans per scenario.

## Simulating network loss

Inside the broker container (or on the bridge), use `tc`/`netem` to add controlled packet loss and compare QoS 0 and QoS 1:

```bash
# 5% loss on the mosquitto interface
docker exec mosquitto tc qdisc add dev eth0 root netem loss 5%
# run the load and compare the orphan span rate with check_jaeger.py
docker exec mosquitto tc qdisc del dev eth0 root
```

## Wire format

```
MQTT 5.0 PUBLISH · User Properties:
  traceparent: 00-<trace_id>-<span_id>-<flags>
  tracestate:  (optional, vendor-specific)
```

This is the standard W3C Trace Context format, as described in the W3C draft [Trace Context: MQTT protocol](https://w3c.github.io/trace-context-mqtt). It interoperates with any OpenTelemetry-compatible consumer.


# Portuguese:
# otel-mqtt — Propagação de Trace Context via MQTT 5.0

PoC de tracing distribuído entre camadas via MQTT, seguindo o padrão OTel.

## Estrutura

```
propagator/
  mqtt_propagator.py   # inject/extract sobre User Properties
  telemetry.py         # TracerProvider + export OTLP -> Collector
edge/edge_producer.py  # span raiz edge.collect, publica MQTT 5.0
fog/fog_gateway.py     # extrai contexto, span filho fog.process, republica
cloud/cloud_consumer.py# extrai contexto, span folha cloud.ingest, persiste
collector/             # config do OTel Collector e do Mosquitto
load/load_gen.py       # carga sintética a taxas controladas
load/baseline_http.py  # cadeia edge-fog-cloud via HTTP, sem MQTT (baseline)
scripts/
  test_propagator.py   # reconstrução causal + tratamento de órfãos
  test_wire.py         # User Properties sobrevivem ao codec de fio MQTT 5.0
  bench_overhead.py    # overhead inject+extract por hop
  run_experiments.py   # matriz taxa×QoS×perda, N repetições, CSV
  check_jaeger.py      # valida árvore no Jaeger via API
docker-compose.yml     # topologia edge-fog-cloud
```

## Como rodar

Testes e benchmark do núcleo (não exigem Docker):

```bash
make test    # valida reconstrução causal e caminho de fio MQTT 5.0
make bench   # mede overhead do propagador, gera scripts/overhead_results.csv
```

Topologia completa (exige Docker):

```bash
make up                       # sobe Mosquitto, Collector, Jaeger, edge/fog/cloud
# abra http://localhost:16686 e busque pelo serviço "cloud-consumer"
make traces                   # valida reconstrução causal no Jaeger
make down
```

## Tratamento de spans órfãos

Quando uma camada recebe uma mensagem sem trace context válido (perda da
original, QoS 0, header corrompido), `start_linked_span` abre uma raiz nova
mas a **marca** com `trace.orphan=true` e `trace.orphan.reason`. Assim órfãos
são contabilizáveis no Jaeger (filtro por tag) em vez de se confundirem com
raízes legítimas. O `run_experiments.py` e o `check_jaeger.py` reportam a
contagem de órfãos marcados por cenário.

## Simular perdas de rede

Dentro do container do broker (ou na ponte), use `tc/netem` para introduzir
perda controlada e comparar QoS 0 vs 1:

```bash
# 5% de perda na interface do mosquitto
docker exec mosquitto tc qdisc add dev eth0 root netem loss 5%
# rode a carga e compare a taxa de spans órfãos via check_jaeger.py
docker exec mosquitto tc qdisc del dev eth0 root
```

## Formato no fio

```
MQTT 5.0 PUBLISH · User Properties:
  traceparent: 00-<trace_id>-<span_id>-<flags>
  tracestate:  (opcional, vendor-specific)
```

Formato W3C Trace Context padrão. Interopera com qualquer consumidor OTel
compatível.
