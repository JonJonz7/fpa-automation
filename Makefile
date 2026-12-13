RECON ?= /Volumes/SSD/dev/recon-engine
PY = PYTHONPATH=src python3

data:            ## company books from the reconciliation engine's healthcare sources
	python3 data/generators/company.py --recon-data $(RECON)/data/healthcare --recon-src $(RECON)/src --out data/sources
build:
	$(PY) -m fpa build
close:           ## whole monthly cycle + Excel pack in out/
	$(PY) -m fpa close
test:
	$(PY) -m pytest -q
demo: clean data close
	$(PY) -m fpa lock-budget "FY2026 Budget" --actor controller.c --role controller
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor analyst.a --role manager || true
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor manager.m --role manager || true
	$(PY) -m fpa review FC-2026-06-base-v1 --actor senior.s --role senior_analyst
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor senior.s --role manager || true
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor manager.m --role manager
	$(PY) -m fpa drill --line Occupancy --period 2026-03 --entity NORTH --rows 5
	$(PY) -m fpa close > /dev/null
	$(PY) -m fpa runs
	$(PY) -m fpa audit
clean:
	rm -rf warehouse out
.PHONY: data build close test demo clean
