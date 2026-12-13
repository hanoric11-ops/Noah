"""Bounded stdio contract for the isolated EvolutionEngine process."""
from __future__ import annotations

EVOLUTION_PROTOCOL = "noah.selfdev.evolution"
EVOLUTION_PROTOCOL_VERSION = 1
EVOLUTION_MAX_MESSAGE_BYTES = 32_768
EVOLUTION_MAX_REQUEST_ID = (1 << 63) - 1
EVOLUTION_MAX_USAGE_ITEMS = 20
EVOLUTION_MAX_TRIGGER_CHARS = 80
