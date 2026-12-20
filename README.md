# ZapretGUI

GitHub-репозиторий: <https://github.com/Cha3er/ZapretGUI>

Полноценное **графическое приложение в стиле Windows 11** (Qt6 Fluent) для управления
**Zapret** (проект [Flowseal/zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube),
v2.0.0, движок `winws2.exe` + Lua) — **без консоли**. Нативный Qt‑стиль `windows11`,
боковая навигация, светлая/тёмная тема следует системе, карточки, родные кнопки/поля/таблицы.

Проект находится на диске **F:** (`F:\ZapretGUI`), **не на диске C:**.
Zapret хранится **внутри папки программы** — `F:\ZapretGUI\zapret` — и скачивается
приложением автоматически с официальных релизов Flowseal (zip, распаковка, без ручных
действий). Если папки `zapret` ещё нет, при запуске она создаётся сама; внешнюю папку
по-прежнему можно указать в верхней панели вручную.

### Автообновление приложения (GitHub Releases)
- При запуске приложение проверяет последний релиз своего GitHub-репозитория
  (`APP_REPO` в `zapretgui/version.py`; при сборке GitHub Actions подставляет
  `owner/repo` автоматически; вручную — вписать `owner/repo` или задать
  переменную окружения `ZAPRETGUI_REPO`).
- Если версия новее — показывает уведомление **«Доступна новая версия ZapretGUI X —
  обновить сейчас?»**. По кнопке «Да» скачивает zip-ассет релиза, запускает bat-helper,
  приложение закрывается, helper заменяет файлы (папку `zapret\`, `.git` и настройки
  не трогает) и перезапускает ZapretGUI.
- На странице «Обновления» есть карточка приложения: текущая версия, проверка и кнопка
  «Обновить приложение».
- Проверка версии Zapret: вкл/выкл в настройках (`utils\check_updates.enabled`, как в
  `service.bat`); при выходе новой версии Zapret приложение предлагает скачать и
  обновить его в `F:\ZapretGUI\zapret` (настройки, IPSet, результаты и fakes сохраняются;
  если служба запущена из этой папки — кратковременно останавливается и перезапускается).
  Первичная установка Zapret сразу включает эту авто-проверку.
- Релиз собирается workflow `.github/workflows/release.yml` по тегу `vX.Y.Z`
  (`APP_VERSION` должен совпадать с тегом): zip содержит исходники + встроенный
  `runtime\pythonw.exe` (embeddable Python 3.13) + `PySide6-Essentials`, поэтому
  **Python на ПК пользователя не нужен**, а исходный код открыт и виден рядом.

## Технологии
**Python 3.13 + PySide6 (Qt 6.12)**, стиль `QStyleFactory "windows11"`. Бэкенд без внешних
зависимостей; UI‑потоки отделены от работы; длительные операции в фоне + отмена.
Для запуска из исходников нужен Python + `python -m pip install PySide6`.
В релизном zip Python и PySide6 уже встроены (`runtime\`).

## Запуск
- **Релизный zip**: распаковать и запустить `run.bat` или `run_gui.vbs` — они сами
  используют `runtime\pythonw.exe`, Python устанавливать не нужно.
- **Из исходников** (нужен установленный Python 3.11+ с PySide6):
  `run.bat`, `run_gui.vbs` или `ZapretGUI.pyw`. Сам по себе `.pyw` без Python
  **не запускается** — это сценарий Python, а не исполняемый файл.
```powershell
pythonw F:\ZapretGUI\ZapretGUI.pyw
# или
python -m zapretgui            # из F:\ZapretGUI
```
- **Опционально один `.exe`**: `build_exe.bat` (PyInstaller `--windowed --onefile`).
  Для exe-версии автообновление ищет в релизе `.exe`-ассет; для портативного zip —
  `ZapretGUI-*-portable.zip`.
- **Для пользователей без Python** рекомендуется именно портативный zip из релизов
  (внутри `runtime\pythonw.exe` + PySide6 + открытые исходники): не нужен Python,
  меньше ложных срабатываний антивирусов, чем у неподписанного onefile `.exe`.
Для публикации релиза: поднять `APP_VERSION` в `zapretgui/version.py`, поставить тег
`vX.Y.Z` и запушить — GitHub Actions соберёт и опубликует `ZapretGUI-vX.Y.Z-portable.zip`.

### Права администратора
Службы, WinDivert, `netsh`, `sc`, запись `hosts`, тесты требуют **администратора**.
Приложение **само перезапускается с повышением прав** (один раз UAC). Отключить:
`ZAPRETGUI_NO_ELEVATE=1`. Консоли пользователь не видит — всё скрыто, вывод в GUI‑лог.

## Что умеет (полный функционал `service.bat`, меню 1–13) + идеи

### Сервис
1. **Установить службу** — выбор стратегии `*.bat` (`general*.bat`, натуральная сортировка);
   аргументы `winws2.exe` **извлекаются тем же кодом, что и service.bat** (включая `--chdir`,
   `--lua-init`, `--template`, `%GameFilter%` и YouTube WS); `sc create zapret …`,
   `sc start`, `net stop/sc delete`, `sc description`, `netsh timestamps=enabled`,
   `HKLM\…\zapret\zapret-discord-youtube` = имя стратегии.
2. **Удалить службы** — `zapret`, `winws`/`winws2`, `WinDivert`, `WinDivert14`, конфликты.
3. **Статус** — служба, стратегия из реестра, `WinDivert/WinDivert14`, `winws2.exe`,
   `WinDivert64.sys`, версия, движок; живой авто‑обновляемый статус.
4. **Перезапустить**, **запустить без службы**, **остановить winws2**, **показать аргументы winws2**.

### Настройки
- **Game Filter** — выкл / TCP+UDP / только TCP / только UDP + диапазоны портов
  (валидация `1024-65535`, `1024-1934,1936-65535`…); `utils\game_filter.enabled`
  (`mode=`,`tcp=`,`udp=`); `GameFilter/GameFilterTCP/GameFilterUDP`; подсказка перезапуска.
- **YouTube WS** — выкл / `ws-fake` / `ws-disorder` / `ws-disorder2`
  (`utils\youtube_ws.enabled`); Lua‑обход WebSocket googlevideo
  (`--wf-tcp-empty`, `--ipcache-hostname`, `wssize-*`).
- **IPSet Filter** — `loaded` / `none` (`203.0.113.113/32`) / `any`; бэкап `ipset-all.txt.backup`.
- **Авто-проверка обновлений** — `utils\check_updates.enabled`.
- **Замена активных fakes** — `ACTIVE_DISCORD_UDP.bin`/`ACTIVE_GAME_UDP.bin`, список `*.bin`, SHA256, текущий.
- **TCP timestamps** — включить `netsh interface tcp set global timestamps=enabled`.

### Обновления
- **Обновить список IPSet** (`.service/ipset-service.txt` → `lists\ipset-all.txt`, бэкап).
- **Обновить hosts-файл** (`.service/hosts`; проверка первой/последней строки; открыть редактор;
  **авто-применение недостающих строк с бэкапом `hosts.zapretgui.bak`**).
- **Проверить обновления Zapret** — `LOCAL_VERSION` vs `.service/version.txt` на GitHub;
  `update_available`; индикатор «▲ Обновление»; при старте если включено, с предложением
  скачать и обновить Zapret в `F:\ZapretGUI\zapret`; кнопка **«Скачать / обновить Zapret»**
  (zip с GitHub → распаковка → замена с сохранением `lists\ipset-all.txt`, флагов,
  `utils\test results`, активных fakes).
- **Автообновление самого ZapretGUI** — см. раздел выше (уведомление при запуске,
  скачивание zip-релиза, замена файлов и перезапуск через helper).
- **Бэкап списков** Zapret.

### Диагностика (Run Diagnostics)
Base Filtering Engine; прокси; TCP timestamps (+включение); Adguard; Killer; Intel Connectivity
Network Service; Check Point; SmartByte; кириллица в пути; OneDrive; `WinDivert64.sys`; VPN;
secure DNS (DohFlags); `youtube` в hosts; конфликт WinDivert; конфликтующие обходы
(`GoodbyeDPI`, `discordfix_zapret`, `winws1`, `winws2`) **+удаление**; **очистка кэша всех Discord**.

### Тесты «какая стратегия лучше» — паритет с service.bat + YouTube
Переключатели режимов, как выбор `[1]`/`[2]` в `service.bat`: **Standard** (HTTP/TLS + ping)
и **DPI checkers** (TCP 16–20 freeze); можно запустить один режим или оба сразу.
- **Победитель категории считается точно как в `test zapret.ps1`**: Standard — максимум
  HTTP OK, при равенстве максимум Ping OK; DPI — максимум OK-проверок; полное равенство —
  побеждает первая по порядку списка стратегия (доп. тай-брейков нет).
- `[1] Standard` дополнительно включает **YouTube real-transfer** (page ~1.5 МБ, видео ~6 МБ
  через range-запрос `googlevideo`, обложка `i.ytimg.com`, TLS-проба до edge-хоста).
- `[2] DPI`: POST случайного 64 KiB `--range`, HTTP/TLS1.2/TLS1.3; OK/UNSUPPORTED/FAIL/
  **LIKELY_BLOCKED**; параллельность; IPSet временно `any` + восстановление (как в service).
- Снимок `winws2` + восстановление; `NO_UPDATE_CHECK=1`; служба `zapret` на время теста
  временно удаляется и восстанавливается. Если стратегия не поднялась за 5 с — один
  повторный запуск (лечит задержку WinDivert после остановки предыдущей).
- Standard- и DPI-сбойные пробы повторяются 1 раз (снижает случайный шум).
- Ping декодируется в OEM-кодировке (на русской Windows `ping.exe` пишет CP866).
- YouTube: почему отдельно — маленькие HEAD-запросы проходят у многих стратегий, а
  большое видео может зависать. Прямая ссылка на `videoplayback` берётся через клиент
  ANDROID_VR (веб-плеер отдаёт только SABR-ссылки; 3 попытки, при неудаче в лог пишется
  причина и видео-проба пропускается). Ссылка запрашивается уже **при запущенной
  стратегии**: без активного обхода YouTube API может быть недоступен, и проба видео
  молча пропадала (попытки — на первой и второй стратегиях). Балл YouTube = 0.60·(успешные проверки) +
  0.30·min(1, скорость видео / 800 КБ/с) + 0.10·min(1, скорость страницы / 400 КБ/с):
  скорость выше порога не даёт преимущества, поэтому джиттер CDN не решает исход.
- Standard- и DPI-пробы при сбое повторяются 1 раз.
- Ping декодируется в OEM-кодировке (на русской Windows `ping.exe` пишет CP866).
- Для теста служба `zapret` **временно удаляется** (как требует оригинал) и **восстанавливается**.
- **Итоговый балл**: **0.30·standard + 0.35·DPI + 0.35·YouTube − 0.5·доля ошибок**
  (в режиме «только DPI» итог = доля OK-проверок, порядок как в service). Если разрыв
  между 1-м и 2-м местом < 0.02, приложение предупреждает, что стратегии «почти равны»
  и стоит проверить YouTube вручную.
- Результат: таблица; **Итог**, а также победители категорий **Standard (как в service)**,
  **DPI (как в service)** и **YouTube**; прогресс; **отмена**; файл
  `utils\test results\test_results_combined_*.txt` (с деталями по YouTube);
  **«Переключиться на лучшую»** / авто.

## Структура
```
F:\ZapretGUI\
  ZapretGUI.pyw  run.bat  run_gui.vbs  build_exe.bat  README.md
  .github\workflows\release.yml  # сборка портативного zip + GitHub Release по тегу v*
  zapret\        # Zapret, автоматически скачанный приложением (не в git)
  zapretgui\
    __main__.py   # самоповышение прав (UAC) + запуск
    gui.py        # PySide6 Qt6 Windows 11 UI
    winutil.py    # sc/netsh/taskkill/registry/процессы/скрытый запуск/UAC
    zapret.py     # логика service.bat + диагностика + проверка версии Zapret
    strategy_args.py  # стратегии + извлечение winws2-аргументов + Game Filter + YouTube WS
    tester.py     # движок тестов: standard + YouTube + dpi в одном проходе + скоринг + выбор лучшей
    updater.py    # автоскачивание Zapret и самообновление ZapretGUI через GitHub Releases
    version.py    # APP_VERSION, APP_REPO
```

## Требования
- **Пользователю релизного zip**: Windows 10/11 x64, права администратора (UAC),
  встроенные `curl.exe`, PowerShell, `sc.exe`, `netsh`, `tasklist/taskkill`,
  интернет для первой загрузки Zapret и обновлений. Python **не требуется**.
- **Для запуска из исходников**: Python 3.11+ (3.13 + Qt 6.12 + PySide6).

## Безопасность
Не перезаписывает Zapret без действия; временные файлы удаляются; IPSet/winws2 восстанавливаются;
`hosts` с бэкапом; обновление самого Zapret через оригинальный проект.
