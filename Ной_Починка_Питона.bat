@echo off
rem Ной — починка среды Питона (runtime/). Режим "silent" — без пауз, для вызова из других батников.
if /i "%~1"=="silent" goto main
chcp 65001 >nul
title Ной — починка среды Питона
cd /d "%~dp0"
:main
set "PYTHONHOME="
set "PYTHONPATH="
if not exist "runtime\python.exe" (
    echo В проекте нет runtime\python.exe — Ной будет использовать системный Питон.
    echo Починка не нужна.
    goto finish
)
call :probe
if "%PROBE%"=="1" (
    call :ensure_pth
    echo Среда Питона runtime/ в порядке — починка не нужна.
    goto finish
)
echo Питон runtime/ сломан: стандартная библиотека не загружается (нет python312.zip).
echo Пробую починку: официальный архив с python.org...
set "URL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
set "TMPZIP=%TEMP%\python312_embed_noah.zip"
if exist "runtime\python312._pth" if not exist "runtime\python312._pth.bak" copy /y "runtime\python312._pth" "runtime\python312._pth.bak" >nul
set "DL=0"
where curl >nul 2>&1 && curl -L --retry 2 -s -o "%TMPZIP%" "%URL%" && set "DL=1"
if not "%DL%"=="1" powershell -NoProfile -Command "try { Invoke-WebRequest -Uri '%URL%' -OutFile '%TMPZIP%' -UseBasicParsing } catch { exit 1 }" >nul 2>&1 && set "DL=1"
if not "%DL%"=="1" goto nodownload
if not exist "%TMPZIP%" goto nodownload
echo Архив скачан — извлекаю python312.zip в runtime/...
powershell -NoProfile -Command "try { Add-Type -AssemblyName System.IO.Compression.FileSystem; $z = [System.IO.Compression.ZipFile]::OpenRead('%TMPZIP%'); $e = $z.GetEntry('python312.zip'); if ($e -ne $null) { [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path (Get-Location) 'runtime\python312.zip'), $true) }; $z.Dispose(); if (-not (Test-Path 'runtime\python312.zip')) { exit 1 } } catch { exit 1 }" >nul 2>&1
del "%TMPZIP%" >nul 2>&1
if not exist "runtime\python312.zip" goto noextract
echo Привожу runtime\python312._pth к рабочему виду (старый сохранён как .bak).
> "runtime\python312._pth" echo python312.zip
>> "runtime\python312._pth" echo .
>> "runtime\python312._pth" echo ..
>> "runtime\python312._pth" echo Lib
>> "runtime\python312._pth" echo Lib\site-packages
>> "runtime\python312._pth" echo import site
call :probe
if "%PROBE%"=="1" (
    echo ГОТОВО: среда Питона починена. Запустите Ной_Разум.bat для проверки Разума.
    goto finish
)
echo Починка не помогла — пришлите Ною этот текст и содержимое runtime\python312._pth
goto finish

:probe
set "PROBE=0"
"runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PROBE=1"
exit /b 0

:ensure_pth
rem v0.29.2: корень проекта (строка «..») обязан быть в путях встроенного
rem Питона, иначе «-m noah...» и скрипты не находят пакет noah.
if not exist "runtime\python312._pth" goto pth_done
findstr /x /l /c:".." "runtime\python312._pth" >nul 2>&1 && goto pth_done
>> "runtime\python312._pth" echo ..
:pth_done
exit /b 0

:nodownload
echo НЕ УДАЛОСЬ СКАЧАТЬ (нет сети, антивирус или блокировка python.org).
goto manual

:noextract
echo НЕ УДАЛОСЬ ИЗВЛЕЧЬ python312.zip из архива.
goto manual

:manual
echo Почините вручную:
echo   1) скачайте файл https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
echo   2) откройте архив и достаньте из него файл python312.zip
echo   3) положите его в папку runtime\ рядом с python.exe
echo   4) в файле runtime\python312._pth должны быть строки:
echo      python312.zip
echo      .
echo      ..
echo      Lib
echo      Lib\site-packages
echo      import site
echo Либо установите обычный Питон 3.10+ с python.org — Ной сам его найдёт.

:finish
if /i not "%~1"=="silent" pause
exit /b 0
