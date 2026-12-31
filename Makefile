PYTHON ?= python3
IP ?= all
JOBS ?= 8
NGSPICE ?= ngspice
-include local.mk
export MODEL NGSPICE
.PHONY: test smoke validate regression replay audit dashboard gate mutation-test qualify history pmu-audit pmu-gate island-audit island-gate

test:
	$(PYTHON) -m unittest discover -s tests -v

smoke:
	$(PYTHON) validate.py smoke --ip $(IP) --jobs $(JOBS)
validate:
	$(PYTHON) validate.py standard --ip $(IP) --jobs $(JOBS)
regression: test
	$(PYTHON) validate.py standard --ip all --jobs $(JOBS)
replay:
	@test -n "$(RUN)" || { echo 'Set RUN to the captured directory'; exit 2; }
	$(PYTHON) validate.py replay --ip $(IP) --run "$(RUN)"
audit:
	$(PYTHON) audit.py --ip $(IP)
dashboard:
	$(PYTHON) dashboard.py --ip $(IP)
gate:
	$(PYTHON) dashboard.py --gate --ip $(IP)
island-audit:
	$(PYTHON) island.py
island-gate:
	$(PYTHON) island.py --gate
pmu-audit:
	$(PYTHON) pmu.py
pmu-gate:
	$(PYTHON) pmu.py --gate
history:
	$(PYTHON) history.py
mutation-test:
	$(PYTHON) mutations.py
qualify: test validate
	$(PYTHON) dashboard.py --gate --ip $(IP)
