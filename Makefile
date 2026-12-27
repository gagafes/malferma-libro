PYTHON ?= /usr/bin/python3

.PHONY: run test gui-test performance-test check translations translations-check deb rpm source portable release

run:
	PYTHONPATH=src $(PYTHON) -B -m malferma_libro

test:
	PYTHONPATH=src $(PYTHON) -B -m unittest discover -s tests -v

gui-test:
	PYTHONPATH=src $(PYTHON) -B packaging/check_gui.py

performance-test:
	PYTHONPATH=src $(PYTHON) -B tests/benchmark_reader.py

translations:
	$(PYTHON) -B packaging/translations.py --compile

translations-check:
	$(PYTHON) -B packaging/translations.py --check

check: test translations-check

deb:
	$(PYTHON) -B packaging/build.py deb

rpm:
	$(PYTHON) -B packaging/build_rpm.py

source:
	$(PYTHON) -B packaging/build.py source

portable:
	$(PYTHON) -B packaging/build_portable.py

release:
	$(PYTHON) -B packaging/build.py all
