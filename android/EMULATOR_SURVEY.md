# Чем запустить Android в Linux-песочнице

Проверен 21 проект: GitHub-метаданные и README получены через API. Это оценка совместимости и источников, не 21 установленный эмулятор. Критерий успеха: загрузить настоящий Android (целевой API 34), установить NoahMobile.apk и проверить Activity, WebView и подключение к изолированному RemoteServer. Подмена ADB, JVM-тесты, мобильный viewport браузера и демонстрация загрузки другого Android не закрывают этот критерий.

| № | Проект | Пригодность в текущей песочнице |
|---:|---|---|
| 1 | [Android Emulator Container Scripts](https://github.com/google/android-emulator-container-scripts) | Упаковка официального эмулятора, документирован KVM; не поставляет альтернативный локальный CPU-режим. |
| 2 | [Android Emulator Runner](https://github.com/ReactiveCircus/android-emulator-runner) | Готовая оркестрация для GitHub runner, полезный образец; SDK и образ всё равно нужны. |
| 3 | [Docker Android](https://github.com/budtmo/docker-android) | Готовый Android 14 контейнер, инструкция требует `/dev/kvm`; Docker отсутствует. |
| 4 | [AndroidSDK Docker](https://github.com/thyrlian/AndroidSDK) | Среда сборки и ручной установки компонентов, не независимый runtime; образы опубликованы в Docker Hub. |
| 5 | [Dock-Droid](https://github.com/sickcodes/dock-droid) | QEMU в Docker, проект отмечает возможность без KVM с ухудшением скорости; зависимости и Android ISO всё равно нужны. |
| 6 | [Redroid](https://github.com/remote-android/redroid-doc) | Android-контейнер, требует binder-устройства ядра и контейнерную среду; здесь они не обнаружены. |
| 7 | [Waydroid](https://github.com/waydroid/waydroid) | Контейнер на Linux, не программная VM; зависит от возможностей ядра, системных образов и окружения. |
| 8 | [Anbox](https://github.com/anbox/anbox) | Архивирован; контейнерная схема не решает отсутствие binder. |
| 9 | [Cuttlefish](https://github.com/google/android-cuttlefish) | Полноценный AOSP-стенд, штатный путь требует KVM, host-пакета и образа. |
| 10 | [crosvm](https://github.com/google/crosvm) | VMM, не поставка Android; на Linux аппаратная виртуализация не устраняет текущий блокер. |
| 11 | [QEMU](https://github.com/qemu/qemu) | Реальный запасной CPU-маршрут через TCG. Нет готового QEMU в песочнице; нужен совместимый Android-x86 ISO, а не произвольный образ от Android Emulator. |
| 12 | [v86](https://github.com/copy/v86) | Программный WASM/x86 без KVM. Потенциальный эксперимент со старым Android; совместимость x86_64/API 34, ADB и WebView не подтверждена. |
| 13 | [Bochs](https://github.com/bochs-emu/Bochs) | Программный x86-эмулятор без KVM. Нужны сборка и пригодный образ; нет готового пути к целевому API 34. |
| 14 | [Qiling](https://github.com/qilingframework/qiling) | Эмулирует отдельные программы и окружения, не готовый виртуальный телефон для установки APK. |
| 15 | [scrcpy](https://github.com/Genymobile/scrcpy) | Экран и управление устройством через ADB; не создаёт устройство. |
| 16 | [Android-x86 9 ISO mirror](https://github.com/ToasterStudiosMods/claude-s-files) | Стороннее зеркало API 28, не цель API 34. HEAD доступен на GitHub, но проба минимального диапазона скачивания упёрлась в недоступный хост релизных файлов. |
| 17 | [AndroidSimulator](https://github.com/nekobyran/AndroidSimulator) | Windows/WHPX и внешний BlissOS; не решение для Linux. |
| 18 | [Robolectric](https://github.com/robolectric/robolectric) | Полезная проверка JVM-логики Android, не загрузка OS и не настоящая WebView APK. |
| 19 | [Appium UiAutomator2](https://github.com/appium/appium-uiautomator2-driver) | Автоматизация UI после запуска устройства; не эмулятор. |
| 20 | [Android Emulator WebRTC](https://github.com/google/android-emulator-webrtc) | Передача изображения/ввода уже работающего эмулятора, не источник образа. |
| 21 | [smolvm](https://github.com/smol-machines/smolvm) | Linux требует `/dev/kvm`; обёртка не добавляет его в песочницу. |

## Практическое решение

1. **Официальный SDK и программная эмуляция** — самый прямой локальный путь. `scripts/noah_android_emulator.sh probe` и `boot` готовы принять SDK как локальные файлы; отсутствие KVM обрабатывается. `dl.google.com` и `android.googlesource.com` не открываются из песочницы; скачивание стороннего ISO через релизный редирект также не работает. Нужен утверждённый источник/локальное предоставление SDK, не повтор того же редиректа.
2. **QEMU TCG + Android-x86** — технический запасной путь, если появится проверенный ISO. Android 9 из изученного зеркала годится лишь как отдельная проверка старой совместимости; не засчитывать за Android 14.
3. **GitHub Actions** — уже запущен [Linux Android workflow 51289161425](https://github.com/hanoric11-ops/Noah/actions/runs/51289161425) на запушенном `aaae827`, без публикации. Это отдельный раннер, не локальная песочница. Параллельно в песочнице доступны PWA/API тесты, не заменяющие APK.
