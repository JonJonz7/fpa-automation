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
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor analyst.a --role manager || true
	$(PY) -m fpa approve FC-2026-06-base-v1 --actor manager.m --role manager
	$(PY) -m fpa audit
clean:
	rm -rf warehouse out
.PHONY: data build close test demo clean
