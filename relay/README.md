# Минимальный VPS-релей Ноя

Лёгкий сервер-релей без внешних зависимостей (работает даже на самом дешёвом VPS
с **512 МБ RAM** и без базы данных). Ной на вашем ПК держит **исходящее**
WebSocket-подключение к релею — белый IP дома и проброс портов на роутере **не нужны**.

## Публичный HTTPS-релей одной командой

На VPS с Docker Compose и OpenSSL направьте DNS-запись домена на сервер
(A, а AAAA — только если IPv6 работает). Откройте входящие TCP 80 и 443 на VPS.
Эти порты должны быть свободны; если на VPS уже есть веб-сервер, используйте
его как reverse proxy вместо запуска второго Caddy.

Из корня checkout на **VPS**:

```bash
bash relay/setup-https.sh relay.example.com
```

Скрипт создаёт два случайных секрета, сохраняет их локально с правами `0600`,
запускает релей вместе с Caddy и при повторном запуске не меняет секреты.
Caddy получает и продлевает TLS-сертификат, порт 8780 наружу не публикуется.
После получения сертификата проверьте `curl --fail https://relay.example.com/health`.

На ПК нажмите **«Создать API-ключ Noah для приложений» → «Подключить релей»**.
Введите `https://relay.example.com` и значение `NOAH_RELAY_SECRET` из
`relay/.https-relay.env` на VPS. Не передавайте секрет релея сторонним сервисам. После
выпуска ключа скопируйте Base URL, API key и Model из окна Ноя
в настройки стороннего OpenAI-совместимого клиента.
При следующих выпусках повторно вводить адрес и секрет не нужно.
`NOAH_RELAY_CLIENT_KEY` требуется для обычных маршрутов мобильного пульта,
но не для API-маршрутов с ключом Noah; при необходимости внесите его отдельно
в настройки релея. Храните `.https-relay.env` на VPS и не передавайте его
сторонним сервисам.

## Быстрый запуск через Docker (рекомендуется)

1. Задайте секрет релея и запустите контейнер (из корня репозитория):
   ```bash
   export NOAH_RELAY_SECRET="$(openssl rand -hex 32)"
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
