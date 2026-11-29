# Workflow-файлы GitHub Actions (ci/)

Здесь лежат три workflow-файла полного чекапа и сборки Ной.
Ставить их нужно в `.github/workflows/` — GitHub-приложение, через
которое Ной пушит коммиты, не имеет права `workflows` (GitHub запрещает
приложениям менять workflow-файлы без этого права), поэтому один раз
файлы нужно добавить вручную:

## Вариант А — через веб-интерфейс GitHub (30 секунд на файл)

1. Откройте файл здесь (например `ci/checkup.yml`), кнопка «Raw»,
   скопируйте содержимое.
2. В репозитории: **Add file → Create new file**, имя
   `.github/workflows/checkup.yml`, вставьте, **Commit**.
3. Повторите для `build_exe.yml` и `build_apk.yml`.

## Вариант Б — с ПК

```bat
mkdir .github\workflows
copy ci\*.yml .github\workflows\
git add .github/workflows
git commit -m "v0.36.0: CI-чекап + сборки exe/apk (workflows из ci/)"
git push
```

## Вариант В — дать приложению право workflows

GitHub → Settings → Applications → установленный GitHub-приложение →
Configuration → Permissions → **Workflows: Read and write** → Save.
После этого попросите Ноя «заверши пуш CI» — файлы лягут сами.

## Что делает каждый workflow

| Файл | Что делает | Бегун | Артефакт |
|---|---|---|---|
| `checkup.yml` | Полный чекап: compileall, pyflakes (F821), pytest-набор, самопроверка Разума, диагностика голоса; отчёты — артефактом и коммитом в `reports/ci/` | windows-latest | noah-checkup-report |
| `build_exe.yml` | PyInstaller-сборка установочного Noah.exe (`scripts/build_exe.py`) | windows-latest | Noah.exe (+ релиз на теге v*) |
| `build_apk.yml` | Gradle-сборка NoahMobile.apk из `android/` | ubuntu-latest | NoahMobile.apk (+ релиз на теге v*) |

После установки: вкладка **Actions** → выбрать workflow → **Run workflow**.
Готовые файлы — в артефактах job'а; на теге `v*` (например `v0.36.0`)
автоматически прикрепляются к релизу, и прямые ссылки из README
(`releases/latest/download/…`) начинают работать.
