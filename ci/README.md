# Workflow-файлы GitHub Actions (.github/workflows/ и ci/)

Все актуальные workflow-файлы уже установлены в `.github/workflows/`,
а каталог `ci/` хранит синхронизированные резервные копии облачных сборок.

## Установленные workflow

| Файл | Назначение | Раннер | Режим запуска |
|---|---|---|---|
| `.github/workflows/checkup.yml` | Облачный чекап: `prepare_release --check`, `compileall`, `pyflakes`, `pytest`, `mind.selftest`, `check_voice --no-mic` | `windows-latest` (облако GitHub) | `push` (`main`, `arena/*`) + вручную (`workflow_dispatch`) |
| `.github/workflows/build_exe.yml` | Сборка `Noah.exe`, `build/Noah_Setup.iss` и `Noah-v*-portable.zip` + `SHA256SUMS.txt` | `windows-latest` (облако GitHub) | Вручную (`workflow_dispatch`) + тег `v*` |
| `.github/workflows/build_apk.yml` | Gradle-сборка `NoahMobile.apk` из `android/` | `ubuntu-latest` (облако GitHub) | Вручную (`workflow_dispatch`) + тег `v*` |
| `.github/workflows/hardware-verify.yml` | Проверка на живом ПК с GPU/аудио/GUI (5 прогонов роя, PrismML CUDA, `verify_hardware.py`) | `self-hosted` (ПК владельца) | **Только вручную** (`workflow_dispatch`, автозапуск по `push` отключён) |

## Как пользоваться

- Облачные проверки (`checkup`, `build_exe`, `build_apk`) выполняются на
  бесплатных серверах GitHub и **не нагружают ПК и GPU владельца**.
- Прогон на реальном железе (`Noah Hardware Verify`) запускается только по
  команде владельца через **Actions → Noah Hardware Verify (self-hosted PC) → Run workflow**.
- При создании релиза (тег `v*`, например `v0.38.0`) `Noah.exe`,
  `Noah_Setup.iss`, `Noah-v*-portable.zip`, `SHA256SUMS.txt` и `NoahMobile.apk`
  автоматически прикрепляются к GitHub Release.
