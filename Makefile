.PHONY: test bench baseline experiments experiments-quick up down logs traces clean

# Testes que rodam sem Docker (validam o nucleo).
test:
	python scripts/test_propagator.py
	python scripts/test_wire.py

# Microbenchmark de overhead, gera CSV.
bench:
	python scripts/bench_overhead.py

# Baseline HTTP sem MQTT
baseline:
	python load/baseline_http.py --rate 100 --duration 20

# Matriz completa de experimentos (exige stack no ar + Docker).
experiments:
	python scripts/run_experiments.py --repeats 5 --duration 20

# Ensaio rápido da matriz (menos cenários).
experiments-quick:
	python scripts/run_experiments.py --quick --repeats 3 --duration 10

# Sobe a topologia completa edge-fog-cloud.
up:
	docker compose up --build -d
	@echo "Jaeger UI: http://localhost:16686"

down:
	docker compose down -v

logs:
	docker compose logs -f edge fog cloud

# Verifica que traces estao chegando ao Jaeger.
traces:
	python scripts/check_jaeger.py

clean: down
	rm -f scripts/overhead_results.csv
