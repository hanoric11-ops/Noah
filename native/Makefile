CXX ?= g++
CXXFLAGS ?= -std=c++20 -O3 -fPIC -Wall -Wextra
BUILD_DIR := build

TARGETS := \
	$(BUILD_DIR)/noah_native_io.so \
	$(BUILD_DIR)/noah_native_index.so \
	$(BUILD_DIR)/noah_game_layer.so

.PHONY: all clean

all: $(TARGETS)

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

$(BUILD_DIR)/noah_native_io.so: src/noah_native_io.cpp | $(BUILD_DIR)
	$(CXX) $(CXXFLAGS) -shared $< -o $@

$(BUILD_DIR)/noah_native_index.so: src/noah_native_index.cpp | $(BUILD_DIR)
	$(CXX) $(CXXFLAGS) -shared $< -o $@

$(BUILD_DIR)/noah_game_layer.so: src/noah_game_layer.cpp | $(BUILD_DIR)
	$(CXX) $(CXXFLAGS) -shared $< -o $@

clean:
	rm -rf $(BUILD_DIR)
