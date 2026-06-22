# otel-mqtt — Propagação de Trace Context via MQTT 5.0

PoC de tracing distribuído entre camadas via MQTT, seguindo o padrão OTel.

A contribuição central é um `TextMapPropagator` do OpenTelemetry que injeta e
extrai o **W3C Trace Context** em **MQTT 5.0 User Properties**, integrado ao
`paho-mqtt` 2.x.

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
