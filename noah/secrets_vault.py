"""Локальный шифрованный сейф секретов, API-ключей и .env-профилей Ноя (clean-room).

Вдохновлён концепциями секрет-менеджмента уровня enterprise, но полностью
реализован с нуля на чистом Python под локальную архитектуру Ноя:
  • Шифрованное хранение в ``<DATA_DIR>/vault/secrets.vault.json`` (права 0600);
  • PBKDF2-HMAC-SHA256 + AES-256-GCM (через ``cryptography`` при наличии) либо
    автономный Encrypt-then-MAC (SHA256-CTR + HMAC-SHA256) исключительно на stdlib;
  • Изолированные среды (``dev``, ``staging``, ``prod`` и пользовательские);
  • Безопасная маскировка значений при чтении и аудите (``sk-••••1234``);
  • Срок действия ключей (``expires_at``), проверка протухших секретов, ротация;
  • Импорт/экспорт ``.env`` (с опциональной инъекцией в текущий процесс);
  • Статический сканер утечек секретов в файлах проекта (API-ключи, приватные
    ключи, JWT, пароли в URL БД).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

from noah.paths import app_data_dir

_DEFAULT_ENV = "dev"
_DEFAULT_ENVS = ("dev", "staging", "prod")
_KDF_ITERATIONS = 120_000
_MAX_AUDIT_EVENTS = 500
_KEY_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,127}$")
_ENV_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_key", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}\b")),
    ("openrouter_key", re.compile(r"\bsk-or-v1-[A-Za-z0-9]{24,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{24,}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("stripe_secret_key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z_]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{18,}\b")),
    ("telegram_bot_token", re.compile(r"\b\d{8,11}:AA[0-9A-Za-z\-_]{30,}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)?PRIVATE KEY-----")),
    ("db_url_password", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s/]+:[^@\s]{6,}@")),
    ("bearer_jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b")),
)

_SCAN_EXTS = {
    ".env", ".py", ".js", ".ts", ".jsx", ".tsx", ".json",
    ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".sh", ".ps1",
}
_SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", ".pytest_cache", ".mypy_cache", "runtime",
}


def mask_secret(value: str) -> str:
    """Вернуть безопасную маску секрета без раскрытия тела."""
    s = str(value or "")
    if not s:
        return ""
    if len(s) <= 4:
        return "•" * len(s)
    if len(s) <= 10:
        return s[:1] + ("•" * (len(s) - 2)) + s[-1:]
    return s[:4] + "••••" + s[-4:]


def _normalize_env(env: str) -> str:
    e = str(env or _DEFAULT_ENV).strip().lower()
    if not _ENV_NAME_RE.match(e):
        raise ValueError(f"Некорректное имя среды «{env}» (ожидается a-z, 0-9, -, _).")
    return e


def _normalize_key(key: str) -> str:
    k = str(key or "").strip()
    if not _KEY_NAME_RE.match(k):
        raise ValueError(f"Некорректное имя ключа «{key}».")
    return k


def _derive_keys(secret_bytes: bytes, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", secret_bytes, salt, _KDF_ITERATIONS, dklen=64)
    return dk[:32], dk[32:64]


def _ctr_stream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Генератор ключевого потока SHA-256 CTR на чистом stdlib."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        blk = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        out.extend(blk)
        counter += 1
    return bytes(out[:length])


def _encrypt_blob(plaintext: bytes, secret_bytes: bytes) -> dict[str, Any]:
    salt = secrets.token_bytes(16)
    enc_key, mac_key = _derive_keys(secret_bytes, salt)
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore

        nonce = secrets.token_bytes(12)
        ct = AESGCM(enc_key).encrypt(nonce, plaintext, b"noah-vault-v1")
        return {
            "v": 1,
            "alg": "aes256gcm",
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
        }
    except Exception:
        nonce = secrets.token_bytes(16)
        ks = _ctr_stream(enc_key, nonce, len(plaintext))
        ct = bytes(a ^ b for a, b in zip(plaintext, ks))
        tag = hmac.new(mac_key, b"noah-vault-v1" + salt + nonce + ct, hashlib.sha256).digest()
        return {
            "v": 1,
            "alg": "sha256ctr-hmac",
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
            "tag": base64.b64encode(tag).decode("ascii"),
        }


def _decrypt_blob(blob: dict[str, Any], secret_bytes: bytes) -> bytes:
    alg = str(blob.get("alg") or "")
    salt = base64.b64decode(blob["salt"])
    nonce = base64.b64decode(blob["nonce"])
    ct = base64.b64decode(blob["ct"])
    enc_key, mac_key = _derive_keys(secret_bytes, salt)

    if alg == "aes256gcm":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore

        return AESGCM(enc_key).decrypt(nonce, ct, b"noah-vault-v1")
    if alg == "sha256ctr-hmac":
        expected = hmac.new(mac_key, b"noah-vault-v1" + salt + nonce + ct, hashlib.sha256).digest()
        got = base64.b64decode(blob.get("tag") or "")
        if not hmac.compare_digest(expected, got):
            raise ValueError("Нарушена целостность или неверен мастер-ключ сейфа.")
        ks = _ctr_stream(enc_key, nonce, len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks))
    raise ValueError(f"Неподдерживаемый алгоритм сейфа: {alg}")


def _chmod_private(path: Path) -> None:
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
    except Exception:
        pass


def parse_dotenv(text: str) -> dict[str, str]:
    """Разобрать текст формата .env в словарь ключ -> значение."""
    out: dict[str, str] = {}
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if not _KEY_NAME_RE.match(k):
            continue
        v = v.strip()
        if (len(v) >= 2) and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        out[k] = v
    return out


def format_dotenv(items: dict[str, str]) -> str:
    """Сформировать валидный .env текст."""
    lines = ["# Generated by Noah Secrets Vault"]
    for k in sorted(items):
        val = str(items[k] or "")
        if any(c in val for c in (" ", "#", '"', "'", "\n", "$")):
            escaped = val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            lines.append(f'{k}="{escaped}"')
        else:
            lines.append(f"{k}={val}")
    return "\n".join(lines) + "\n"


def scan_project_leaks(root_path: str | Path, *, max_files: int = 1200) -> dict[str, Any]:
    """Статический сканер утечек секретов/API-ключей в проекте (safe, без чтения бинарников)."""
    root = Path(root_path).resolve()
    if not root.exists():
        return {"ok": False, "error": f"Путь не найден: {root}", "findings": []}

    targets: list[Path] = []
    if root.is_file():
        targets = [root]
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fn in filenames:
                p = Path(dirpath) / fn
                if p.name.startswith(".env") or p.suffix.lower() in _SCAN_EXTS:
                    targets.append(p)
                    if len(targets) >= max_files:
                        break
            if len(targets) >= max_files:
                break

    findings: list[dict[str, Any]] = []
    for p in targets:
        try:
            if p.stat().st_size > 1_000_000:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        rel = p.name if root.is_file() else str(p.relative_to(root)).replace("\\", "/")
        for ln_no, line in enumerate(txt.splitlines(), 1):
            stripped = line.strip()
            if not stripped or "REDACTED" in stripped or "example" in stripped.lower():
                continue
            for kind, pat in _LEAK_PATTERNS:
                m = pat.search(line)
                if m:
                    findings.append({
                        "file": rel,
                        "line": ln_no,
                        "kind": kind,
                        "preview": mask_secret(m.group(0)),
                        "hint": "Перенесите значение в vault_secrets и подставляйте через .env при запуске.",
                    })
                    break
            if len(findings) >= 200:
                break
        if len(findings) >= 200:
            break

    return {
        "ok": True,
        "root": str(root),
        "scanned_files": len(targets),
        "findings_count": len(findings),
        "clean": len(findings) == 0,
        "findings": findings,
    }


class SecretsVault:
    """Шифрованный локальный сейф секретов Ноя с поддержкой сред и аудита."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        passphrase: str | None = None,
    ) -> None:
        base = Path(data_dir) if data_dir is not None else Path(app_data_dir())
        self.vault_dir = base / "vault"
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self.vault_file = self.vault_dir / "secrets.vault.json"
        self.key_file = self.vault_dir / ".vault.key"
        self._explicit_pass = passphrase.encode("utf-8") if passphrase else None

    def _master_secret(self) -> bytes:
        if self._explicit_pass is not None:
            return self._explicit_pass
        if self.key_file.is_file():
            raw = self.key_file.read_bytes().strip()
            if len(raw) >= 16:
                return raw
        key_b = secrets.token_urlsafe(48).encode("ascii")
        self.key_file.write_bytes(key_b)
        _chmod_private(self.key_file)
        return key_b

    def _load_payload(self) -> dict[str, Any]:
        if not self.vault_file.is_file():
            return {
                "envs": {e: {} for e in _DEFAULT_ENVS},
                "audit": [],
                "created_at": time.time(),
            }
        blob = json.loads(self.vault_file.read_text(encoding="utf-8"))
        plain = _decrypt_blob(blob, self._master_secret())
        data = json.loads(plain.decode("utf-8"))
        if not isinstance(data.get("envs"), dict):
            data["envs"] = {e: {} for e in _DEFAULT_ENVS}
        if not isinstance(data.get("audit"), list):
            data["audit"] = []
        return data

    def _save_payload(self, data: dict[str, Any]) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        blob = _encrypt_blob(raw, self._master_secret())
        tmp = self.vault_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(blob, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.vault_file)
        _chmod_private(self.vault_file)

    @staticmethod
    def _record_audit(data: dict[str, Any], op: str, env: str, key: str = "", detail: str = "") -> None:
        audit = data.setdefault("audit", [])
        audit.append({
            "ts": round(time.time(), 3),
            "op": op,
            "env": env,
            "key": key,
            "detail": detail,
        })
        if len(audit) > _MAX_AUDIT_EVENTS:
            del audit[: len(audit) - _MAX_AUDIT_EVENTS]

    def list_envs(self) -> list[dict[str, Any]]:
        data = self._load_payload()
        out = []
        for env_name in sorted(set(_DEFAULT_ENVS) | set(data["envs"].keys())):
            bucket = data["envs"].get(env_name) or {}
            out.append({"env": env_name, "count": len(bucket)})
        return out

    def set_secret(
        self,
        key: str,
        value: str,
        *,
        env: str = _DEFAULT_ENV,
        note: str = "",
        ttl_days: int = 0,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        env_n = _normalize_env(env)
        key_n = _normalize_key(key)
        val_s = str(value or "")
        if not val_s:
            raise ValueError("Значение секрета не может быть пустым.")
        now = time.time()
        expires_at = (now + int(ttl_days) * 86400.0) if int(ttl_days or 0) > 0 else 0.0

        data = self._load_payload()
        bucket = data["envs"].setdefault(env_n, {})
        prev = bucket.get(key_n) or {}
        version = int(prev.get("version") or 0) + 1
        bucket[key_n] = {
            "value": val_s,
            "note": str(note or "").strip()[:240],
            "tags": [str(t).strip()[:32] for t in (tags or []) if str(t).strip()][:8],
            "version": version,
            "created_at": float(prev.get("created_at") or now),
            "updated_at": now,
            "expires_at": expires_at,
        }
        self._record_audit(data, "set", env_n, key_n, f"v{version}")
        self._save_payload(data)
        return {
            "ok": True,
            "env": env_n,
            "key": key_n,
            "version": version,
            "masked": mask_secret(val_s),
            "expires_at": expires_at,
        }

    def list_secrets(self, *, env: str = _DEFAULT_ENV) -> list[dict[str, Any]]:
        env_n = _normalize_env(env)
        data = self._load_payload()
        bucket = data["envs"].get(env_n) or {}
        now = time.time()
        items: list[dict[str, Any]] = []
        for k in sorted(bucket):
            rec = bucket[k] or {}
            exp = float(rec.get("expires_at") or 0.0)
            items.append({
                "key": k,
                "env": env_n,
                "masked": mask_secret(str(rec.get("value") or "")),
                "version": int(rec.get("version") or 1),
                "note": rec.get("note") or "",
                "tags": list(rec.get("tags") or []),
                "updated_at": float(rec.get("updated_at") or 0.0),
                "expires_at": exp,
                "expired": bool(exp > 0 and now >= exp),
            })
        return items

    def get_secret(
        self,
        key: str,
        *,
        env: str = _DEFAULT_ENV,
        unmask: bool = False,
    ) -> dict[str, Any]:
        env_n = _normalize_env(env)
        key_n = _normalize_key(key)
        data = self._load_payload()
        rec = (data["envs"].get(env_n) or {}).get(key_n)
        if not rec:
            return {"ok": False, "error": f"Секрет «{key_n}» в среде «{env_n}» не найден."}
        val = str(rec.get("value") or "")
        self._record_audit(data, "read_plain" if unmask else "read_masked", env_n, key_n)
        self._save_payload(data)
        exp = float(rec.get("expires_at") or 0.0)
        return {
            "ok": True,
            "env": env_n,
            "key": key_n,
            "masked": mask_secret(val),
            "value": val if unmask else mask_secret(val),
            "version": int(rec.get("version") or 1),
            "note": rec.get("note") or "",
            "expired": bool(exp > 0 and time.time() >= exp),
        }

    def delete_secret(self, key: str, *, env: str = _DEFAULT_ENV) -> dict[str, Any]:
        env_n = _normalize_env(env)
        key_n = _normalize_key(key)
        data = self._load_payload()
        bucket = data["envs"].get(env_n) or {}
        if key_n not in bucket:
            return {"ok": False, "error": f"Секрет «{key_n}» не найден в среде «{env_n}»."}
        del bucket[key_n]
        self._record_audit(data, "delete", env_n, key_n)
        self._save_payload(data)
        return {"ok": True, "env": env_n, "key": key_n}

    def check_expiring(self, *, within_days: int = 7) -> list[dict[str, Any]]:
        data = self._load_payload()
        now = time.time()
        horizon = now + max(1, int(within_days)) * 86400.0
        out: list[dict[str, Any]] = []
        for env_name, bucket in (data.get("envs") or {}).items():
            for k, rec in (bucket or {}).items():
                exp = float((rec or {}).get("expires_at") or 0.0)
                if exp > 0 and exp <= horizon:
                    out.append({
                        "env": env_name,
                        "key": k,
                        "expired": exp <= now,
                        "days_left": round((exp - now) / 86400.0, 1),
                    })
        out.sort(key=lambda x: x["days_left"])
        return out

    def import_dotenv(self, content_or_path: str, *, env: str = _DEFAULT_ENV) -> dict[str, Any]:
        env_n = _normalize_env(env)
        src = str(content_or_path or "")
        p = Path(src)
        text = p.read_text(encoding="utf-8") if ("\n" not in src and len(src) < 400 and p.is_file()) else src
        parsed = parse_dotenv(text)
        if not parsed:
            return {"ok": False, "error": "Не найдено ни одной пары KEY=VALUE."}
        data = self._load_payload()
        bucket = data["envs"].setdefault(env_n, {})
        now = time.time()
        for k, v in parsed.items():
            prev = bucket.get(k) or {}
            ver = int(prev.get("version") or 0) + 1
            bucket[k] = {
                "value": v,
                "note": prev.get("note") or "imported .env",
                "tags": list(prev.get("tags") or []),
                "version": ver,
                "created_at": float(prev.get("created_at") or now),
                "updated_at": now,
                "expires_at": float(prev.get("expires_at") or 0.0),
            }
        self._record_audit(data, "import_dotenv", env_n, detail=f"{len(parsed)} keys")
        self._save_payload(data)
        return {"ok": True, "env": env_n, "imported": sorted(parsed.keys()), "count": len(parsed)}

    def export_dotenv(
        self,
        *,
        env: str = _DEFAULT_ENV,
        out_path: str | Path | None = None,
        inject_process: bool = False,
    ) -> dict[str, Any]:
        env_n = _normalize_env(env)
        data = self._load_payload()
        bucket = data["envs"].get(env_n) or {}
        kv = {k: str((rec or {}).get("value") or "") for k, rec in bucket.items()}
        if inject_process:
            for k, v in kv.items():
                os.environ[k] = v
        rendered = format_dotenv(kv)
        saved_to = ""
        if out_path:
            p = Path(out_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rendered, encoding="utf-8")
            _chmod_private(p)
            saved_to = str(p)
        self._record_audit(
            data,
            "export_dotenv",
            env_n,
            detail=f"keys={len(kv)} inject={bool(inject_process)}",
        )
        self._save_payload(data)
        return {
            "ok": True,
            "env": env_n,
            "count": len(kv),
            "keys": sorted(kv.keys()),
            "injected": bool(inject_process),
            "saved_to": saved_to,
            "dotenv": "" if saved_to else rendered,
        }

    def rotate_master_key(self, new_passphrase: str | None = None) -> dict[str, Any]:
        """Перешифровать сейф новым ключом устройства или новой мастер-фразой."""
        data = self._load_payload()
        if new_passphrase is not None:
            self._explicit_pass = new_passphrase.encode("utf-8")
        else:
            self._explicit_pass = None
            new_k = secrets.token_urlsafe(48).encode("ascii")
            self.key_file.write_bytes(new_k)
            _chmod_private(self.key_file)
        self._record_audit(data, "rotate_master_key", "all")
        self._save_payload(data)
        return {"ok": True, "vault_file": str(self.vault_file)}

    def audit_log(self, limit: int = 30) -> list[dict[str, Any]]:
        data = self._load_payload()
        lim = max(1, min(200, int(limit or 30)))
        return list(reversed((data.get("audit") or [])[-lim:]))


_DEFAULT_VAULT: SecretsVault | None = None


def get_vault() -> SecretsVault:
    global _DEFAULT_VAULT
    expected_dir = Path(app_data_dir()) / "vault"
    if _DEFAULT_VAULT is None or _DEFAULT_VAULT.vault_dir != expected_dir:
        _DEFAULT_VAULT = SecretsVault()
    return _DEFAULT_VAULT
