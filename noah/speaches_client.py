"""Лёгкий OpenAI-совместимый клиент Speaches для мультиязычных TTS и STT.

Совместим с `speaches-ai/speaches` (бывший faster-whisper-server):
  • GET  /health
  • GET  /v1/models
  • GET  /v1/audio/voices (опционально)
  • POST /v1/audio/speech        (OpenAI TTS → WAV)
  • POST /v1/audio/transcriptions (OpenAI STT → JSON text)

Не требует установки самого сервера в комплект Ной: если пользователь запустил
локальный или домашний контейнер `speaches` (например http://127.0.0.1:8000) и
включил `voice.speaches.enabled = true`, Ной умеет синтезировать/распознавать на
любом языке; при недоступности сервера аккуратно откатывается на встроенный
Blue TTS v3 и LocalEars (GigaAM / faster-whisper).
"""
from __future__ import annotations

import uuid
from pathlib import Path
from urllib.parse import urlparse


def _validate_base_url(base_url: str) -> str:
    u = str(base_url or "http://127.0.0.1:8000").strip().rstrip("/")
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Некорректный Speaches URL: {base_url!r}")
    return u


class SpeachesClient:
    """HTTP-клиент для OpenAI-совместимого аудио-сервера Speaches."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        api_key: str = "",
        timeout: float = 12.0,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.api_key = str(api_key or "").strip()
        self.timeout = max(2.0, float(timeout or 12.0))

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def check_health(self) -> dict:
        import requests
        models: list[str] = []
        voices: list[str] = []
        ok = False
        err = ""
        try:
            from noah.supervisor import guard_outbound_url
            wl_ok, wl_msg = guard_outbound_url(self.base_url, service=f"Speaches ({self.base_url})")
            if not wl_ok:
                return {"ok": False, "base_url": self.base_url, "models": [], "voices": [], "error": wl_msg}
        except Exception:
            pass
        try:
            r = requests.get(f"{self.base_url}/health", headers=self._headers(), timeout=min(4.0, self.timeout))
            ok = r.status_code < 400
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        try:
            rm = requests.get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=min(5.0, self.timeout))
            if rm.ok:
                ok = True
                data = rm.json() or {}
                models = [str(m.get("id")) for m in (data.get("data") or []) if m.get("id")]
        except Exception:
            pass
        try:
            rv = requests.get(f"{self.base_url}/v1/audio/voices", headers=self._headers(), timeout=min(5.0, self.timeout))
            if rv.ok:
                vd = rv.json()
                if isinstance(vd, list):
                    voices = [str(x.get("voice_id") or x.get("name") or x) for x in vd]
                elif isinstance(vd, dict):
                    voices = [str(x) for x in (vd.get("voices") or vd.get("data") or [])]
        except Exception:
            pass
        return {"ok": ok, "base_url": self.base_url, "models": models, "voices": voices, "error": err}

    def synthesize_wav(
        self,
        text: str,
        *,
        voice: str = "af_heart",
        model: str = "speaches-ai/Kokoro-82M-v1.0-ONNX",
        speed: float = 1.0,
        out_dir: str | Path | None = None,
    ) -> Path:
        import requests
        t = str(text or "").strip()
        if not t:
            raise ValueError("Пустой текст для синтеза Speaches")
        payload = {
            "model": str(model or "speaches-ai/Kokoro-82M-v1.0-ONNX"),
            "input": t,
            "voice": str(voice or "af_heart"),
            "response_format": "wav",
            "speed": max(0.5, min(2.0, float(speed or 1.0))),
        }
        from noah.supervisor import guard_outbound_url, WhitelistBlockedError
        wl_ok, wl_msg = guard_outbound_url(self.base_url, service=f"Speaches ({self.base_url})")
        if not wl_ok:
            raise WhitelistBlockedError(self.base_url, reason=wl_msg)
        headers = {**self._headers(), "Content-Type": "application/json"}
        resp = requests.post(
            f"{self.base_url}/v1/audio/speech",
            json=payload,
            headers=headers,
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Speaches TTS HTTP {resp.status_code}: {resp.text[:160]}")
        if not resp.content or len(resp.content) < 44:
            raise RuntimeError("Speaches TTS вернул пустой аудиопоток")
        if out_dir is None:
            from noah.paths import speech_root
            target_dir = speech_root()
        else:
            target_dir = Path(out_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / f"noah_speaches_{uuid.uuid4().hex[:10]}.wav"
        out_path.write_bytes(resp.content)
        return out_path

    def transcribe_wav(
        self,
        wav_path: str | Path,
        *,
        model: str = "Systran/faster-whisper-small",
        language: str = "en",
        prompt: str = "",
    ) -> dict:
        import requests
        p = Path(wav_path)
        if not p.is_file():
            raise FileNotFoundError(f"WAV не найден: {p}")
        data = {
            "model": str(model or "Systran/faster-whisper-small"),
            "response_format": "json",
        }
        if language and language != "auto":
            data["language"] = str(language).split("-")[0].lower()
        if prompt:
            data["prompt"] = str(prompt)
        from noah.supervisor import guard_outbound_url, WhitelistBlockedError
        wl_ok, wl_msg = guard_outbound_url(self.base_url, service=f"Speaches ({self.base_url})")
        if not wl_ok:
            raise WhitelistBlockedError(self.base_url, reason=wl_msg)
        with p.open("rb") as fh:
            files = {"file": (p.name, fh, "audio/wav")}
            resp = requests.post(
                f"{self.base_url}/v1/audio/transcriptions",
                data=data,
                files=files,
                headers=self._headers(),
                timeout=self.timeout,
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"Speaches STT HTTP {resp.status_code}: {resp.text[:160]}")
        js = resp.json() or {}
        return {
            "text": str(js.get("text") or "").strip(),
            "no_speech_prob": 0.1,
            "avg_logprob": -0.25,
            "engine": "speaches",
        }
