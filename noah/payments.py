"""Платёжные шаблоны и безопасная проверка вебхуков для проектов Ноя (Этап 5: platega).

Обеспечивает коммерциализацию веб-приложений, создаваемых в генераторе Ноя:
  • генерация параметров заказа и безопасной платёжной ссылки Platega
    (``https://platega.com/pay``) с проверкой суммы, валюты и DLP-очисткой;
  • XSS-безопасный HTML-сниппет виджета оплаты для встраивания в витрины;
  • проверка HMAC-SHA256 подписи входящего вебхука в постоянном времени
    (``hmac.compare_digest``) без хранения/логирования секретов.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import math
import urllib.parse
import uuid

from noah.gateway import redact_sensitive_text
from noah.supervisor import inspect_outgoing_text

VALID_CURRENCIES = ("RUB", "USD", "EUR")
PLATEGA_CHECKOUT_URL = "https://platega.com/pay"


def create_platega_order(
    title: str,
    amount: float,
    order_id: str = "",
    currency: str = "RUB",
    merchant_id: str = "",
) -> dict:
    """Сформировать безопасный заказ и ссылку оплаты Platega (без сетевого запроса)."""
    raw_title = str(title or "").strip()
    if not raw_title:
        return {"ok": False, "error": "Укажите название товара или услуги."}
    dlp_ok, why = inspect_outgoing_text(raw_title)
    if not dlp_ok:
        return {"ok": False, "error": f"Заблокировано DLP ({why})."}
    clean_title = redact_sensitive_text(raw_title)
    if "[СКРЫТО]" in clean_title:
        return {"ok": False, "error": "Заблокировано DLP (обнаружен токен/секрет)."}

    try:
        amt = float(amount)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Некорректная сумма заказа."}
    if not math.isfinite(amt) or amt <= 0 or amt > 10_000_000:
        return {"ok": False, "error": "Сумма должна быть положительным конечным числом."}
    amt = round(amt, 2)

    cur = str(currency or "RUB").strip().upper()
    if cur not in VALID_CURRENCIES:
        cur = "RUB"

    oid = str(order_id or "").strip()
    if not oid:
        oid = f"ord_{uuid.uuid4().hex[:10]}"
    else:
        oid = "".join(ch for ch in oid if ch.isalnum() or ch in ("-", "_"))[:48] or f"ord_{uuid.uuid4().hex[:10]}"

    merch = "".join(ch for ch in str(merchant_id or "").strip() if ch.isalnum() or ch in ("-", "_"))[:48]
    params = {
        "order_id": oid,
        "amount": f"{amt:.2f}",
        "currency": cur,
        "title": clean_title[:120],
    }
    if merch:
        params["merchant_id"] = merch
    checkout_url = f"{PLATEGA_CHECKOUT_URL}?{urllib.parse.urlencode(params)}"
    return {
        "ok": True,
        "order_id": oid,
        "amount": amt,
        "currency": cur,
        "title": clean_title[:120],
        "merchant_id": merch,
        "checkout_url": checkout_url,
    }


def payment_widget_html(order: dict) -> str:
    """Собрать XSS-безопасный HTML-блок оплаты Platega для вставки в витрину."""
    if not order or not order.get("ok"):
        return ""
    title_e = html.escape(str(order.get("title") or "Заказ"))
    oid_e = html.escape(str(order.get("order_id") or ""))
    amt_e = html.escape(f"{float(order.get('amount') or 0):.2f} {order.get('currency') or 'RUB'}")
    url_e = html.escape(str(order.get("checkout_url") or PLATEGA_CHECKOUT_URL), quote=True)
    return (
        f'<section class="card platega-checkout" id="checkout">\n'
        f'  <h3>Оплата через Platega</h3>\n'
        f'  <p>Заказ <strong>{oid_e}</strong>: {title_e} — <b>{amt_e}</b></p>\n'
        f'  <a class="pay-btn" href="{url_e}" target="_blank" rel="noopener noreferrer">Оплатить {amt_e}</a>\n'
        f'</section>\n'
    )


def verify_platega_webhook(
    payload: bytes | str | dict,
    signature_hex: str,
    secret: str,
) -> bool:
    """Проверить HMAC-SHA256 подпись вебхука Platega в постоянном времени."""
    sec = str(secret or "").encode("utf-8")
    sig = str(signature_hex or "").strip().lower()
    if sig.startswith("sha256="):
        sig = sig[7:]
    if not sec or not sig or len(sig) != 64:
        return False
    if isinstance(payload, dict):
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    elif isinstance(payload, str):
        raw = payload.encode("utf-8")
    elif isinstance(payload, (bytes, bytearray)):
        raw = bytes(payload)
    else:
        return False
    expected = hmac.new(sec, raw, hashlib.sha256).hexdigest().lower()
    return hmac.compare_digest(expected, sig)
