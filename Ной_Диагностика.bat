@echo off
chcp 65001 >nul
title Ной - диагностика голоса
cd /d "%~dp0"

echo Открываю окно диагностики голоса Ной...

rem ---------- где Питон ----------
if exist "runtime\python.exe" goto :runtime_ok
echo Встроенный Питон (runtime\python.exe) не найден - пробую системный...
python check_voice.py --gui
if errorlevel 1 (
  echo.
  echo Окно недоступно - запускаю консольный режим...
  python check_voice.py
)
goto :finish

rem ---------- здоровье встроенного Питона ----------
:runtime_ok
rem Стандартная библиотека: python312.zip или Lib\encodings.
rem Без неё Питон умирает при старте: No module named 'encodings'.
if exist "runtime\python312.zip" goto :run
if exist "runtime\Lib\encodings" goto :run
call :heal
if errorlevel 1 goto :failed

rem ---------- диагностика ----------
:run
runtime\python.exe check_voice.py --gui
if errorlevel 1 (
  echo.
  echo Окно недоступно - запускаю консольный режим...
  runtime\python.exe check_voice.py
)
goto :finish

:failed
echo.
echo Автопочинка не удалась - детали в voice_report.txt, открываю ниже.

goto :finish

:finish
if not exist "voice_report.txt" call :stub_report
if exist "voice_report.txt" (
  echo.
  echo Отчёт готов: voice_report.txt - открываю блокнот...
  start "" notepad "voice_report.txt"
)
echo.
pause
exit /b 0

rem ---------- починка рантайма ----------
:heal
echo.
echo === Среда Питона Нои повреждена: нет стандартной библиотеки python312.zip ===
echo Питон умирает при старте с ошибкой No module named 'encodings'.
echo Пробую восстановить: официальный дистрибутив python.org, ~11 МБ, один раз.
set "EMBED_URL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
set "EMBED_TMP=%TEMP%\noah_python_embed.zip"
set "EMBED_DIR=%TEMP%\noah_python_embed"
if exist "%EMBED_TMP%" goto :extract
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -Uri '%EMBED_URL%' -OutFile '%EMBED_TMP%' -UseBasicParsing } catch { exit 1 }"
if errorlevel 1 echo Скачать дистрибутив не удалось (нет интернета до python.org?).
if errorlevel 1 goto :report_no_python
:extract
if exist "%EMBED_DIR%\python312.zip" goto :copy_zip
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Expand-Archive -Path '%EMBED_TMP%' -DestinationPath '%EMBED_DIR%' -Force } catch { exit 1 }"
if errorlevel 1 echo Распаковать архив не удалось.
if errorlevel 1 goto :report_no_python
:copy_zip
copy /y "%EMBED_DIR%\python312.zip" "runtime\python312.zip" >nul
if errorlevel 1 echo Скопировать python312.zip в runtime не удалось.
if errorlevel 1 goto :report_no_python
if exist "runtime\python312._pth" copy /y "runtime\python312._pth" "runtime\python312._pth.bak" >nul
> "runtime\python312._pth" (
  echo python312.zip
  echo .
  echo Lib
  echo Lib\site-packages
  echo import site
)
echo Починено: python312.zip на месте, python312._pth обновлён. Запускаю диагностику...
echo.
exit /b 0

rem ---------- отчёт, если Питон починить не вышло ----------
:report_no_python
> "voice_report.txt" echo ДИАГНОСТИКА ГОЛОСА НОЙ
>> "voice_report.txt" echo Дата: %DATE% %TIME%
>> "voice_report.txt" echo.
>> "voice_report.txt" echo ПРОБЛЕМА: встроенный Питон Нои повреждён - не хватает стандартной
>> "voice_report.txt" echo библиотеки python312.zip, Питон умирает при старте с ошибкой
>> "voice_report.txt" echo No module named 'encodings'.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Автопочинке помешало: нет интернета до python.org, либо архив не
>> "voice_report.txt" echo скачался или не распаковался.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo ЧТО ДЕЛАТЬ:
>> "voice_report.txt" echo 1) Проверь интернет и запусти Ной_Диагностика.bat ещё раз - починка
>> "voice_report.txt" echo    повторится автоматически.
>> "voice_report.txt" echo 2) Либо вручную: скачать архив
>> "voice_report.txt" echo    https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
>> "voice_report.txt" echo    распаковать и скопировать файл python312.zip в папку runtime Нои.
>> "voice_report.txt" echo 3) Пришли этот файл Ною в чат с ИИ.
exit /b 1

rem ---------- заглушка отчёта, если Питон умер по иной причине ----------
:stub_report
> "voice_report.txt" echo ДИАГНОСТИКА ГОЛОСА НОЙ
>> "voice_report.txt" echo Дата: %DATE% %TIME%
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Питон завершился, не успев написать отчёт. Сделай скриншот этого окна
>> "voice_report.txt" echo и пришли Ною вместе с этим файлом.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Если выше в окне была ошибка No module named 'encodings' - запусти
>> "voice_report.txt" echo Ной_Диагностика.bat ещё раз: батник сам поставит стандартную
>> "voice_report.txt" echo библиотеку python312.zip с python.org.
exit /b 0
