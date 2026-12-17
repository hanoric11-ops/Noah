# Минимальный VPS-релей Ноя

Лёгкий сервер-релей без внешних зависимостей (работает даже на самом дешёвом VPS
с **512 МБ RAM** и без базы данных). Ной на вашем ПК держит **исходящее**
WebSocket-подключение к релею — белый IP дома и проброс портов на роутере **не нужны**.

## Быстрый запуск через Docker (рекомендуется)

1. Задайте секрет релея и запустите контейнер (из корня репозитория):
   ```bash
   export NOAH_RELAY_SECRET="$(openssl rand -hex 24)"
   echo "NOAH_RELAY_SECRET=$NOAH_RELAY_SECRET"
   docker compose -f relay/docker-compose.yml up -d --build
   ```
2. Закройте порт 8780 простым reverse-proxy с автоматическим HTTPS (например Caddy):
   ```caddyfile
   <ваш-домен-релея> {
       reverse_proxy 127.0.0.1:8780
   }
   ```

## Запуск через systemd (без Docker)

```bash
sudo mkdir -p /opt/noah-relay
sudo cp relay/noah_relay.py /opt/noah-relay/noah_relay.py
echo "NOAH_RELAY_SECRET=$(openssl rand -hex 24)" | sudo tee /etc/noah-relay.env
sudo chmod 600 /etc/noah-relay.env
sudo cp relay/noah-relay.service /etc/systemd/system/noah-relay.service
sudo systemctl daemon-reload
sudo systemctl enable --now noah-relay
```

## Подключение Ноя (на ПК и телефоне)

1. На ПК в **Настройки → Автоматизации / Удалённый доступ** (или в `config.json` → `remote.relay`):
   - `url`: `wss://<ваш-домен-релея>/ws/pc` (или `https://<ваш-домен-релея>`)
   - `secret`: ваш `NOAH_RELAY_SECRET`
   - `node_id`: `default`
2. Добавьте `<ваш-домен-релея>` в Надзирателе (`allowed_hosts_extra`) кнопкой в настройках релея.
3. Для OpenAI-совместимого API создайте Noah API-ключ в настройках приложения. Если релей включён, Noah автоматически покажет стабильный Base URL вида `https://<ваш-домен-релея>/n/<node_id>/k/<key-id>/v1`; каждому ключу соответствует отдельный URL-путь. Для `/v1/models` и `/v1/chat/completions` используйте этот URL и secret ключа как Bearer. Отдельный `X-Relay-Key` не требуется для этих узких маршрутов; обычные маршруты релея по-прежнему защищены настройкой relay client key. Ключ и его URL остаются привязаны к сохранённому ID после перезапуска Noah.
4. В приложении **NoahMobile.apk** укажите:
   - Режим: **Авто (LAN → VPS-релей → Telegram)**
   - Адрес VPS-релея: `https://<ваш-домен-релея>`
   - Токен Ноя: содержимое файла `data/noah.token` с вашего ПК.
