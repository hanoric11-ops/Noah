---
name: noah-voice-work
description: Works with Noah's voice system: ears, mouth, diagnostics. Use when the user asks about or works with voice.
---

1. Уши — stt_gigaam.py / faster-whisper (распознавание), валидатор
     от галлюцинаций.
2. Рот — voice_engine.py: Blue TTS v3 (единственный), DSP-отделка.
3. Диагностика — check_voice.py: честный отчёт в voice_report.txt.
4. Управление из интерфейса — voice.wake_toggle, voice.speak.

Gotchas:
• Голос работает локально, без интернета.
• При ошибках — честный отчёт, а не молчание.
• Не отправляйте голосовые данные в интернет.
