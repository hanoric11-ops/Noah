# Проверка NoahMobile без Android SDK

Для проверки сетевого транспорта (парсинг ссылки подключения, HTTP-статусы,
заголовки, ответы Telegram) можно запустить существующие JUnit-тесты напрямую:

```bash
python scripts/test_android_transport.py \
  --junit /path/to/junit-4.13.2.jar \
  --hamcrest /path/to/hamcrest-core-1.3.jar \
  --json-jar /path/to/json-20240303.jar
```

По умолчанию нужен JDK 17+ (`java` и `javac`). Для среды с JRE и отдельным
компилятором Eclipse укажите `--java /path/to/java --ecj /path/to/ecj.jar`.
Если доступен исходный код JSON-java нужной версии вместо JAR, используйте
`--json-src /path/to/JSON-java/src/main/java`. Скрипт не скачивает зависимости
и удаляет временные `.class` после прогона.

Это не сборка APK: Android UI, WebView, разрешения и запуск через `noah://`
проверяются только установленным приложением. Для этого предусмотрен workflow
`Build NoahMobile.apk (Android)` с включённой проверкой в эмуляторе.
