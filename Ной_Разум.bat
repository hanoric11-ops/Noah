@echo off
chcp 65001 >nul
title Ной — проверка Разума
rem v0.29.2: самопроверка запускается прямым скриптом noah\mind\selftest.py —
rem встроенный Питон с python312._pth изолирован и через «-m noah...» пакет
rem noah не находил (ModuleNotFoundError). Добавлены выбор папки проекта
rem (как в Ной.bat), проверка наличия пакета noah\ и запасной отчёт при сбое.
set "PYTHONHOME="
set "PYTHONPATH="
set "PROJ="
if exist "%~dp0noah\" set "PROJ=%~dp0"
if not defined PROJ if exist "C:\models\Noah\Noah\noah\" set "PROJ=C:\models\Noah\Noah\"
if not defined PROJ if exist "C:\models\Noah\noah\" set "PROJ=C:\models\Noah\"
if not defined PROJ set "PROJ=%~dp0"
cd /d "%PROJ%"

set "PYEXE="
call :pickpython
if not defined PYEXE (
    echo Среда Питона Ной сломана — пробую починку ^(интернет нужен один раз^)...
    call "Ной_Починка_Питона.bat" silent
    call :pickpython
)
if not defined PYEXE (
    call :fail_report
    goto openreport
)

echo Питон: %PYEXE%
if not exist "noah\__init__.py" (
    echo В папке проекта нет пакета noah\ — копия Ной устарела или неполная.
    call :fail_report_oldcopy
    goto openreport
)
echo Проверяю Разум Ной (память, саморазвитие, модули)...
echo Без сети, без микрофона, без изменений кода.
echo.
"%PYEXE%" "noah\mind\selftest.py" --report "Разум_отчёт.txt"
if not exist "Разум_отчёт.txt" call :fail_report_run

:openreport
if exist "Разум_отчёт.txt" (
    start "" notepad "Разум_отчёт.txt"
) else (
    echo Отчёт не создался — запишите текст ошибки и пришлите Ною в чат.
    pause
)
goto :eof

:pickpython
if exist "runtime\python.exe" (
    "runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PYEXE=runtime\python.exe"
)
if not defined PYEXE python -c "import encodings" >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE py -c "import encodings" >nul 2>&1 && set "PYEXE=py"
exit /b 0

:fail_report
> "Разум_отчёт.txt" echo ПРОВЕРКА РАЗУМА НЕ СОСТОЯЛАСЬ — среда Питона Ной сломана.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Что делал: проверил runtime\python.exe, системный python, py —
>> "Разум_отчёт.txt" echo ни один не загружает стандартную библиотеку (ModuleNotFoundError: encodings).
>> "Разум_отчёт.txt" echo Автопочинка (Ной_Починка_Питона.bat) тоже не сработала:
>> "Разум_отчёт.txt" echo нет сети, антивирус блокирует python.org, или архив не распаковался.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Как починить вручную:
>> "Разум_отчёт.txt" echo   1) запустите Ной_Починка_Питона.bat двойным кликом — там полная инструкция;
>> "Разум_отчёт.txt" echo   2) либо скачайте https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip,
>> "Разум_отчёт.txt" echo      достаньте из архива файл python312.zip и положите в папку runtime\ рядом с python.exe;
>> "Разум_отчёт.txt" echo   3) проверьте файл runtime\python312._pth — в нём должны быть строки:
>> "Разум_отчёт.txt" echo      python312.zip / . / .. / Lib / Lib\site-packages / import site
>> "Разум_отчёт.txt" echo   4) либо установите обычный Питон 3.10+ с python.org — Ной сам его найдёт.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Пришлите этот файл Ною в чат — продолжим починку вместе.
exit /b 0

:fail_report_oldcopy
> "Разум_отчёт.txt" echo ПРОВЕРКА РАЗУМА НЕ СОСТОЯЛАСЬ — в папке проекта нет пакета noah\.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Питон исправен, но рядом с батником нет файла noah\__init__.py —
>> "Разум_отчёт.txt" echo локальная копия проекта устарела или распакована не целиком.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Как починить:
>> "Разум_отчёт.txt" echo   1) скачайте свежую версию проекта с GitHub: кнопка Code, затем Download ZIP,
>> "Разум_отчёт.txt" echo      и распакуйте поверх этой папки, соглашаясь на замену файлов;
>> "Разум_отчёт.txt" echo   2) либо, если это git-копия: откройте папку, правый клик — Git Bash Here,
>> "Разум_отчёт.txt" echo      команда: git pull
>> "Разум_отчёт.txt" echo Папка noah\ обязательна — без неё не работает ни Разум, ни сам Ной.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Пришлите этот файл Ною в чат — продолжим починку вместе.
exit /b 0

:fail_report_run
> "Разум_отчёт.txt" echo ПРОВЕРКА РАЗУМА НЕ СОСТОЯЛАСЬ — Питон упал до записи отчёта.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Что делал: запускал noah\mind\selftest.py через %PYEXE%.
>> "Разум_отчёт.txt" echo Вероятные причины: антивирус остановил Питон, среда runtime\
>> "Разум_отчёт.txt" echo повреждена или в копии проекта не хватает файлов.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Как починить:
>> "Разум_отчёт.txt" echo   1) запустите Ной_Починка_Питона.bat двойным кликом и повторите проверку;
>> "Разум_отчёт.txt" echo   2) если снова упадёт — распакуйте свежую версию проекта поверх старой.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Текст ошибки из этого окна, если он был, пришлите Ною в чат.
exit /b 0
