CXX ?= g++
CPPFLAGS += -Iinclude
CXXFLAGS ?= -std=c++20 -O3 -fPIC -Wall -Wextra
BUILD_DIR := build

ifeq ($(OS),Windows_NT)
  EXT := .dll
else
  EXT := .so
endif

TARGETS := \
	$(BUILD_DIR)/noah_native_io$(EXT) \
	$(BUILD_DIR)/noah_native_index$(EXT) \
	$(BUILD_DIR)/noah_game_layer$(EXT) \
	$(BUILD_DIR)/noah_native_text$(EXT)

.PHONY: all clean

all: $(TARGETS)

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

$(BUILD_DIR)/noah_native_io$(EXT): src/noah_native_io.cpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -shared $< -o $@

$(BUILD_DIR)/noah_native_index$(EXT): src/noah_native_index.cpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -shared $< -o $@

$(BUILD_DIR)/noah_game_layer$(EXT): src/noah_game_layer.cpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -shared $< -o $@

$(BUILD_DIR)/noah_native_text$(EXT): src/noah_native_text.cpp | $(BUILD_DIR)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -shared $< -o $@

clean:
	rm -rf $(BUILD_DIR)
