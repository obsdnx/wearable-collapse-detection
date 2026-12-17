# Common tasks. Run `make help` to list them.
PY      := .venv/bin/python
BIN     := .venv/bin
BUILD   := /tmp/fall-detection-tests
CPP_SRC := $(shell git ls-files '*.cpp' '*.h' '*.ino')

.PHONY: help setup fmt lint test serve stop

help:  ## List tasks
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-6s %s\n", $$1, $$2}'

setup:  ## Create .venv and install dev tools
	python3 -m venv .venv
	$(BIN)/pip install -r requirements-dev.txt

fmt:  ## Auto-format Python and C++
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .
	$(BIN)/clang-format -i $(CPP_SRC)

lint:  ## Check formatting and lint without changing files
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/clang-format --dry-run --Werror $(CPP_SRC)

serve:  ## Start all servers (heart rate via Wi-Fi, fall sensor via USB)
	@echo "Stopping any existing servers..."
	@pkill -f heart_rate_page.py 2>/dev/null; pkill -f debug_bridge.py 2>/dev/null; sleep 1; true
	@echo "Starting heart-rate page (Wi-Fi)..."
	@$(PY) tools/heart_rate_page.py --no-browser &
	@sleep 2
	@echo "Starting debug bridge (fall sensor USB)..."
	@$(PY) tools/debug_bridge.py &
	@echo "Bridge API:   http://127.0.0.1:8771"

stop:  ## Stop all servers
	@pkill -f heart_rate_page.py 2>/dev/null; pkill -f debug_bridge.py 2>/dev/null; echo "Stopped."

test:  ## Run Python and C++ tests
	$(PY) -m unittest tests.test_record_imu tests.test_collect tests.test_alerts tests.test_heart_rate
	mkdir -p $(BUILD)
	c++ -std=c++17 -Wall -Wextra -Werror tests/fall_detector_test.cpp -o $(BUILD)/fall_detector_test
	$(BUILD)/fall_detector_test
	c++ -std=c++17 -Wall -Wextra -Werror tests/ai_detector_test.cpp -o $(BUILD)/ai_detector_test
	$(BUILD)/ai_detector_test
