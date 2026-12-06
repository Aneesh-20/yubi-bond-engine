PYTHON ?= python3
PYTHONPATH := src
SAMPLES_DIR := src/bond_engine/samples

.PHONY: run test bench compliance ui clean docker-run

run:
	@echo "=== Running Yubi Bond Engine Sample Evaluation (Single + Mixed Batch + Malformed Isolation) ==="
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bond_engine.cli --input $(SAMPLES_DIR)/single_us_treasury.json --output /tmp/yubi_single_out.json --summary --pretty
	@echo ""
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bond_engine.cli --input $(SAMPLES_DIR)/batch_mixed_conventions.json --output /tmp/yubi_batch_out.json --workers 2 --summary --pretty
	@echo ""
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bond_engine.cli --input $(SAMPLES_DIR)/batch_with_malformed.json --output /tmp/yubi_malformed_out.json --workers 2 --summary --pretty
	@echo ""
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

bench:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) tests/benchmark.py --seed 20261205 --trials 5 --batch-size 400 --workers 4

compliance:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) tests/verify_compliance.py

ui:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bond_engine.server --host 127.0.0.1 --port 8000

docker-run:
	docker build -t yubi-bond-engine:latest .
	docker run --rm yubi-bond-engine:latest

clean:
	rm -rf .pytest_cache __pycache__ src/**/__pycache__ tests/**/__pycache__ /tmp/yubi_single_out.json /tmp/yubi_batch_out.json /tmp/yubi_malformed_out.json
