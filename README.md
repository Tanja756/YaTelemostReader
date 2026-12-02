# telemost-reader

CLI и Python-библиотека для чтения и отправки сообщений в **групповых чатах Яндекс Телемоста** (бывший Яндекс Мессенджер) от имени обычного пользователя — без бота и без ограничений официального Bot API.

Инструмент авторизуется cookie вашей браузерной сессии, поэтому видит все ваши чаты: личные, групповые и треды, — вместе с историей, которая была до появления бота. По умолчанию telemost-reader только **читает**: не ставит реакции и не отмечает чаты прочитанными. Отправка текста — отдельная команда `send`, которая всегда спрашивает подтверждение (кроме явного `--yes`).

> ⚠️ Протокол неофициальный: он восстановлен по веб-клиенту Телемоста (версия 211.3.0). Яндекс может изменить его без предупреждения. Используйте на свой страх и риск и в рамках правил организации.

## Установка

### Требования

| Компонент | Версия | Зачем |
|---|---|---|
| Python | 3.12+ | язык и `asyncio` |
| SQLite | с модулем FTS5 | локальный архив и полнотекстовый поиск; отдельный сервер БД не нужен |
| [uv](https://docs.astral.sh/uv/) | любая свежая | рекомендуемый менеджер зависимостей и venv |
| pip | 23+ | альтернатива uv |

Проверить Python и FTS5:

```bash
python3 --version
python3 -c "import sqlite3; print('SQLite', sqlite3.sqlite_version); sqlite3.connect(':memory:').execute('create virtual table f using fts5(x)'); print('FTS5 ok')"
```

Если при запуске появляется `no such module: fts5`, используйте Python, установленный через `uv` (он собран с FTS5), либо системный Python с пакетом `sqlite`/`libsqlite3`, включающим FTS5.

### Зависимости

Runtime-зависимости из `pyproject.toml`:

| Пакет | Версия | Назначение |
|---|---|---|
| `colorama` | >= 0.4.6 | цветной вывод в терминале и Windows-консоли |
| `httpx` | >= 0.27 | HTTP API `messenger.360.yandex.ru` |
| `msgpack` | >= 1.0 | кадры Xiva WebSocket |
| `websockets` | >= 14 | соединение с `wss://ws.push.yandex.ru` |

Дополнительно для разработки:

| Пакет | Версия | Назначение |
|---|---|---|
| `pytest` | >= 8 | тесты |
| `ruff` | >= 0.9 | линтер и форматтер |

Остальное — стандартная библиотека: `sqlite3`, `argparse`, `asyncio`, `json`, `csv`, `dataclasses`.

Готовые списки зависимостей лежат в [requirements.txt](requirements.txt) (runtime) и [requirements-dev.txt](requirements-dev.txt) (runtime + pytest/ruff). Версии в них зафиксированы по `uv.lock`.

### Вариант 1 — uv (рекомендуется)

```bash
cd /путь/к/telemost-reader

# только рабочая версия
uv sync

# рабочая версия + pytest и ruff
uv sync --extra dev

# проверка
uv run telemost-reader --version
uv run telemost-reader --help
```

`uv sync` создаёт `.venv`, ставит зависимости по `uv.lock` и регистрирует команду `telemost-reader`.

### Вариант 2 — pip и venv

```bash
cd /путь/к/telemost-reader

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e .         # для тестов: python -m pip install -e ".[dev]"

telemost-reader --version
telemost-reader --help
```

Вместо установки entrypoint можно запускать модуль:

```bash
python -m telemost_reader --help
```

### Вариант 3 — requirements.txt

Если нужен обычный `pip`-воркфлоу без `pip install -e .`:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

python -m pip install -r requirements.txt
python -m pip install -e . --no-deps

telemost-reader --version
```

Для тестов и линтера:

```bash
python -m pip install -r requirements-dev.txt
python -m pip install -e . --no-deps
```

`requirements.txt` содержит только runtime-пакеты; `requirements-dev.txt` подключает его через `-r requirements.txt` и добавляет `pytest` и `ruff`. Оба файла можно использовать в CI или в существующем venv.

### Проверка установки

Без cookie работают только справка и офлайн-команды:

```bash
uv run telemost-reader --version
uv run telemost-reader chats --archive --db /tmp/test.db   # создаст пустой архив
```

После настройки cookie (следующий раздел):

```bash
uv run telemost-reader whoami
uv run telemost-reader chats
```

## Cookie сессии

Телемост не выдаёт ботам историю, поэтому `telemost-reader` авторизуется как обычный пользователь — заголовком `Cookie` из вашего браузера. Cookie даёт полный доступ к аккаунту, обращайтесь с ним как с паролем.

### 1. Как получить Cookie

1. Откройте [telemost.360.yandex.ru](https://telemost.360.yandex.ru) и войдите в рабочий аккаунт.
2. Откройте DevTools: `F12`, `Ctrl+Shift+I` (Windows/Linux) или `⌥⌘I` (macOS).
3. Перейдите на вкладку **Network**.
4. В фильтре введите `messenger.360.yandex.ru` (или `api/`).
5. Откройте любой чат или обновите страницу — появится запрос `POST https://messenger.360.yandex.ru/api/`.
6. Выберите этот запрос → **Headers** → блок **Request Headers**.
7. Скопируйте значение заголовка `Cookie` целиком (кнопка «Copy value» или выделить всё).

В скопированной строке обязателен `Session_id`, например:

```text
Session_id=...|1234567890.; yandexuid=...; ...
```

Нужен именно **Request Headers → Cookie**, не `Set-Cookie` из ответа. Строка длинная — копируйте целиком, не обрезайте.

### 1a. Конвертер Cookie

Если DevTools показывает таблицу `Name / Value` (как в панели Application → Cookies) или cURL, не собирайте строку вручную:

```bash
uv run telemost-reader cookie-convert
```

Команда попросит вставить данные и закончить пустой строкой. Она понимает:

- таблицу `Name / Value` с табами, двумя или одним пробелом между колонками;
- заголовок `Cookie: name=value; ...`;
- cURL с `-H 'Cookie: ...'`;
- JSON-объект или массив `{name, value}`, в том числе обёртку вида `{"Куки запроса": {...}}`;
- готовую строку `TELEMOST_COOKIE=...` из `.env`.

Без `--write` команда печатает готовую строку `TELEMOST_COOKIE=...` в stdout. С `--write` — записывает её в файл, сохраняя остальные переменные и выставляя права `600`:

```bash
uv run telemost-reader cookie-convert --write .env
```

Можно передать данные из файла или буфера обмена:

```bash
uv run telemost-reader cookie-convert --input cookies.txt --write .env
pbpaste | uv run telemost-reader cookie-convert --write .env        # macOS
xclip -selection clipboard -o | uv run telemost-reader cookie-convert --write .env  # Linux/X11
```

Псевдоним команды — `telemost-reader cookie`. Конвертер не печатает сам Cookie при `--write`, только количество найденных куки и путь к файлу.

### 2. Куда вставить Cookie

Есть четыре равнозначных способа. Выберите один.

#### Способ A — `.env` в каталоге проекта (самый простой)

Файл `telemost-reader/.env` уже добавлен в `.gitignore`. Он автоматически читается, когда команда запускается из каталога проекта:

```bash
cd /путь/к/telemost-reader

cat > .env <<'EOF'
TELEMOST_COOKIE=СЮДА_ВСТАВЬТЕ_ВЕСЬ_COOKIE
EOF

chmod 600 .env
```

`TELEMOST_COOKIE=` — один раз, дальше вся строка Cookie без переносов. Кавычки вокруг значения необязательны; если используете, то только парные `'...'` или `"..."`.

#### Способ B — глобальный конфиг (работает из любого каталога)

```bash
mkdir -p ~/.config/telemost-reader

printf 'TELEMOST_COOKIE=%s\n' 'СЮДА_ВСТАВЬТЕ_ВЕСЬ_COOKIE' \
  > ~/.config/telemost-reader/.env

chmod 600 ~/.config/telemost-reader/.env
```

Теперь `telemost-reader` можно запускать из любого места.

В Windows этот же путь выглядит как `C:\Users\<имя>\.config\telemost-reader\.env`. `chmod` там не работает — создайте файл вручную и ограничьте доступ средствами Windows (свойства файла → «Только для владельца»). `printf` в PowerShell/cmd тоже проще заменить созданием файла в редакторе.

#### Способ C — переменная окружения

```bash
export TELEMOST_COOKIE='СЮДА_ВСТАВЬТЕ_ВЕСЬ_COOKIE'
telemost-reader whoami
```

Подходит для CI, контейнеров и разовых запусков. Не сохраняйте cookie в истории shell (`export` с `HISTCONTROL=ignorespace` или используйте файл).

#### Способ D — свой env-файл

```bash
telemost-reader --env /путь/к/my-telemost.env whoami
# или
export TELEMOST_ENV=/путь/к/my-telemost.env
```

Файл должен содержать строку `TELEMOST_COOKIE=...`.

### 3. Приоритет источников

Если задано несколько источников, используется первый подходящий:

1. `--env PATH`;
2. переменная окружения `TELEMOST_COOKIE`;
3. файл из `TELEMOST_ENV`;
4. `./.env` в текущем каталоге;
5. `~/.config/telemost-reader/.env`;
6. `~/.config/telemost-mcp/.env` (совместимость с telemost-mcp).

Явно указанный `--env` не откатывается к другим источникам: если файла нет или в нём нет `TELEMOST_COOKIE`, будет ошибка.

### 4. Обновление протухшего Cookie

Cookie перечитывается перед каждым HTTP-запросом и при переподключении Xiva. Если сессия истекла:

1. получите новый Cookie по инструкции выше;
2. замените строку `TELEMOST_COOKIE=...` в том же файле;
3. повторите команду — перезапускать ничего не нужно.

Если клиент уже запущен в режиме `watch`, он переподключится с новым cookie при следующем запросе.

### 5. Если не работает

| Симптом | Причина и решение |
|---|---|
| `Нужен Cookie авторизованной сессии` | не найден env-файл или в нём нет `TELEMOST_COOKIE`; проверьте путь через `--env` и приоритет источников |
| `В Cookie ... нет Session_id` | скопирован не тот заголовок или только значение `Session_id`; нужен весь `Cookie` из Request Headers |
| `не найден uid (ожидается Session_id=...\|123.)` | строка обрезана; скопируйте Cookie целиком |
| `Яндекс отклонил сессию (HTTP 401/403)` | cookie протух или выбран не тот аккаунт; получите новый |
| Xiva `4401 auth error` сразу после конвертации | в `.env` попали кавычки/запятые из JSON; перезапустите `cookie-convert --write .env` на исходных данных и проверьте `whoami` |
| `Permission denied` при чтении `.env` | проверьте `chmod 600` и владельца файла |
| Предупреждение `Cookie-файл доступен другим пользователям` | выполните `chmod 600 <файл>` |
| Пустой список чатов | проверьте, что вошли в рабочий аккаунт Яндекс 360, а не в личный |

### 6. Безопасность

- Не коммитьте `.env`: он уже в `.gitignore`, но проверьте `git status`.
- Держите файл с правами `600`: `chmod 600 .env`.
- Cookie в чате/тикете — это утечка; после публикации перевыпустите сессию (выйдите и войдите заново) и обновите файл.
- Архив `~/.local/share/telemost-reader/archive.db` тоже создаётся с правами `600`; в нём лежит переписка.

## Быстрый старт

```bash
# Преобразовать Cookie из DevTools и сохранить в .env
uv run telemost-reader cookie-convert --write .env

# Кто я
uv run telemost-reader whoami

# Групповые чаты, свежие сверху
uv run telemost-reader chats

# Прочитать последние 50 сообщений чата (с ответами в тредах)
uv run telemost-reader read "Релизы"

# Отправить сообщение (спросит подтверждение) и сохранить его в архив
uv run telemost-reader send "Релизы" "Выкатили 2026.12"

# Загрузить 30 дней переписки всех групп в локальный архив
uv run telemost-reader sync --days 30

# Поиск по архиву: префиксы находят любые формы слов
uv run telemost-reader search "PROJ-123"

# Выгрузить чат в Markdown
uv run telemost-reader export --chat "Релизы" --format md -o релизы.md
```

## Команды

| Команда | Что делает |
|---|---|
| `whoami` | Текущий пользователь: имя, email, uid, guid, организация. |
| `cookie-convert` | Интерактивно превратить таблицу/заголовок/cURL/JSON из DevTools в `TELEMOST_COOKIE`; `--write .env` сохраняет в файл. |
| `chats` | Список групп по убыванию активности. `--query` — фильтр по названию, `--all` — вместе с личными диалогами, `--archive` — из локального архива. |
| `read CHAT` | Последние сообщения чата деревом ответов. `--flat` — плоская хронология, `--limit`, `--before`, `--no-threads`, `--archive` — из архива, `--color` — оформление. |
| `send CHAT ТЕКСТ` | Отправить текстовое сообщение. Спрашивает подтверждение; `--yes` — без вопроса, `--dry-run` — только показать, `--important`, `--no-archive`. |
| `thread THREAD_ID` | Родительское сообщение и ответы треда. |
| `info CHAT` | Название, описание, роль и участники с должностями и отделами. |
| `sync` | Загрузить переписку в архив. `--days N`, `--chat`, `--all`, `--no-threads`. `--days 0` — вся история. |
| `search QUERY` | Поиск по архиву (префиксы, любые формы слов) или `--remote` — поиск на сервере. `--chat`, `--limit`. |
| `export` | Выгрузка архива: `--format md\|jsonl\|json\|csv`, `--chat`, `--days`, `--out`, `--all`, `--no-threads`. |
| `watch` | Следить за новыми сообщениями и тредами, писать в архив и печатать. `--interval`, `--once`, `--chat`, `--groups-file`, `--retry-delay`, `--max-retry-delay`. |
| `stats` | Размер архива, число диалогов и период. |
| `prune` | Удалить сообщения старше `--days` (по умолчанию 30). `--dry-run` — только посчитать. |

`CHAT` — это `chat_id` или уникальная часть названия. Если подстрока совпала с несколькими чатами, команда покажет кандидатов и попросит уточнить.

### Иерархия ответов

Telemost присылает ответ на сообщение не отдельным полем, а внутри `ForwardedMessages` с `Type: 1` (текст) или `Type: 3` (медиа): там лежит исходное сообщение с `Timestamp`, `SeqNo`, автором и вложениями. `Type: 2` — это пересылка, часто из другого чата, она остаётся в `forwarded`.

`read` по умолчанию строит из этих ссылок дерево:

```text
[10:08] Анна Смирнова
  Номер: ХК-000000 … не работает КСО

    ↳ [10:22] Иван Петров
      Перестановка ПО, работоспособность восстановлена

        ↳ [10:24] Пётр Смирнов
          +
```

Если родительское сообщение не попало в страницу (`--limit`), `read` подтягивает его отдельным запросом (до 20 родителей), а `read --archive` — из SQLite. Если родителя нет и в архиве, ответ остаётся корнем со строкой `↳ ответ на [время] автор: текст`. Плоский хронологический список — `read --flat`; в JSON у каждого сообщения есть `reply_to.ts_mcs`, поэтому дерево можно восстановить программно. В Markdown-экспорте связь показывается строкой `> ↳ ответ на …`.

Новые сообщения из `sync` и `watch` сохраняют `reply_to` в БД, поэтому после любого обновления архива `read --archive` строит по ним ту же иерархию. Если ответ пришёл на сообщение, которого ещё нет в архиве, он сохранится со ссылкой `reply_to`; когда родитель появится в базе, дерево соберётся автоматически.

### Листание истории

`read` отдаёт страницу в хронологическом порядке. Чтобы получить предыдущую, передайте в `--before` значение `ts_mcs` самого старого сообщения (или время в ISO 8601):

```bash
uv run telemost-reader read "Бэкенд" --limit 100 --json > page.json
uv run telemost-reader read "Бэкенд" --before 1790161512000000
```

### Отправка сообщений

`send` пишет в чат от вашего имени. Перед отправкой команда показывает чат и текст и ждёт `y`/`да`:

```bash
uv run telemost-reader send "Релизы" "Выкатили 2026.12"
```

Проверить адресата, ничего не отправляя:

```bash
uv run telemost-reader send "Релизы" "Выкатили 2026.12" --dry-run
```

Для скриптов и дежурных ботов:

```bash
uv run telemost-reader send "Релизы" "Дежурство принял" --yes --json
```

Флаги:

- `--yes` — не спрашивать подтверждение;
- `--dry-run` — показать чат и текст и выйти;
- `--important` — пометить сообщение как важное (`IsImportant`);
- `--no-archive` — не сохранять отправленное в SQLite.

После успешной отправки сервер возвращает `TimestampMcs`, `SeqNo` и `Version`, а команда сразу пишет сообщение в локальный архив, не дожидаясь `sync`. В `--json`:

```json
{
  "chat_id": "0/0/…",
  "ts": "2026-12-02T10:05:11+03:00",
  "ts_mcs": 1790000000000000,
  "seq_no": 42,
  "version": 1,
  "status": 1,
  "name": "Проект X",
  "important": false,
  "archived": true
}
```

Если сервер отказал, команда печатает статус и подсказку: `NO_SUCH_CHAT`, `SENDER_NOT_IN_CHAT`, `DUPLICATE`, `THROTTLED`, `RATE_LIMIT_EXCEEDED`, `PUSH_UNAUTHORIZED` и т. д. Код возврата — 1.

Удаление доступно в библиотеке: `await client.delete_message(chat_id, ts_mcs)`. После удаления в истории остаётся «надгробие» с `Deleted: true`; ближайший `sync` обновит запись в архиве.

> Отправка идёт через тот же Xiva-сокет методом `push` с `ClientMessage.Plain`. Протокол неофициальный: проверяйте чат и текст перед подтверждением.

### Экспорт

```bash
# Весь архив в JSONL — по сообщению на строку
uv run telemost-reader export --format jsonl -o archive.jsonl

# Только последние 7 дней, все группы, с тредами, в CSV для Excel
uv run telemost-reader export --days 7 --format csv -o week.csv

# Один чат в Markdown
uv run telemost-reader export --chat "Релизы" --format md -o релизы.md
```

Markdown сгруппирован по дням; ответы в тредах раскрываются под родительским сообщением. CSV пишется с BOM и открывается в Excel без настроек кодировки. Файлы создаются с правами `600`.

### Цветной вывод

Цвета включаются автоматически, только когда вывод идёт в терминал:

- название группы — белым на синем фоне;
- дата — голубым, автор — жёлтым;
- важные сообщения (`ClientMessage.Plain.IsImportant`) — дата и автор белым на красном фоне с указателем `[!!! ВАЖНОЕ !!!]`.

Управление:

```bash
telemost-reader read "Проект X" --color always
telemost-reader read "Проект X" --color never
telemost-reader watch --color always
```

- `auto` (по умолчанию) — цвета только в TTY;
- `always` — принудительно, удобно для скриншотов;
- `never` — без ANSI;
- `NO_COLOR=1` отключает цвета в режиме `auto`;
- `--json` всегда выводит чистый JSON без ANSI, даже с `--color always`.

В `--json` важность доступна как `"important": true`, в Markdown — как `[!!! ВАЖНОЕ !!!]` в заголовке сообщения, в CSV — колонка `important`.

### Наблюдение за новыми сообщениями

```bash
uv run telemost-reader watch --interval 60
```

Каждый блок вывода подписан группой:

```text
=== Проект X ===

[2026-12-01 19:05] Иван Петров
  …

=== Бэкенд ===

[2026-12-01 19:07] Пётр Смирнов
  …
```

Если архива ещё нет, первый проход покажет последнюю страницу каждого чата и запомнит позицию; дальше печатаются только новые сообщения. С `--json` вывод идёт построчным JSONL, и в каждой строке есть поле `chat` с названием группы (для треда — `Группа › тред …`).

#### Файл групп для мониторинга

По умолчанию `watch` следит за всеми группами. Чтобы ограничить список, создайте `watch.txt`:

```text
# Одна строка — один чат: chat_id или название.
# Пустые строки и строки, начинающиеся с #, игнорируются.

Проект X
Бэкенд
# 0/0/00000000-0000-0000-0000-000000000000
```

Где ищется файл:

1. `--groups-file PATH` (или `-g PATH`) — явно указанный файл;
2. `TELEMOST_WATCH_FILE` — путь из переменной окружения;
3. `./watch.txt` — файл в текущем каталоге;
4. `~/.config/telemost-reader/watch.txt` — глобальный конфиг.

Если файл найден и содержит хотя бы одну группу, `watch` мониторит только их. Если файла нет, он пуст или содержит только комментарии — мониторинг идёт по всем группам. Это позволяет держать `watch.txt` в проекте и включать нужные чаты, просто раскомментируя строки.

Названия можно указывать частично, если совпадение однозначно. При неоднозначности или опечатке команда завершится с ошибкой и номером строки — молча пропускать группы она не будет.

`--chat "Название"` остаётся для разового запуска по одной группе и имеет приоритет над файлом (файл при этом игнорируется с предупреждением).

Готовый шаблон: [watch.example.txt](watch.example.txt). Рабочий `watch.txt` уже создан рядом и добавлен в `.gitignore`.

#### Сетевые ошибки

`watch` не завершается при временном обрыве Xiva, таймауте или сетевой ошибке:

- ошибка пишется в `stderr` с названием группы;
- остальные группы в этом цикле продолжают опрашиваться;
- повтор идёт с экспоненциальной паузой: `--retry-delay` (по умолчанию 5 с) удваивается до `--max-retry-delay` (по умолчанию 60 с);
- после успешного цикла пауза сбрасывается;
- позиция `last` не теряется, поэтому после восстановления связи сообщения дочитываются с места обрыва, без дублей.

```bash
uv run telemost-reader watch --interval 60 --retry-delay 5 --max-retry-delay 120
```

Если истёк cookie (`AuthError`), `watch` останавливается — повторять бессмысленно, нужно обновить `.env`.

С `--once` повторов нет: ошибки печатаются, команда завершается с кодом `1`.

## Архив и приватность

- По умолчанию архив лежит в `~/.local/share/telemost-reader/archive.db`, каталог `700`, файл `600`.
- `sync` перезаписывает запрошенное окно, поэтому удалённые в Телемосте сообщения исчезают и из архива.
- `prune --days 30` удаляет старые сообщения; `stats` показывает, что осталось.
- Cookie даёт полный доступ к аккаунту. Не коммитьте env-файл; используйте `chmod 600`.
- Всё прочитанное попадает в историю вашего терминала/скриптов. Архив — обычный SQLite: при необходимости его можно зашифровать сторонними средствами.

### Что не попадает в git

`.gitignore` закрывает типовые источники утечек:

- `.env`, `.env.*` (кроме `.env.example`), cookie-файлы, ключи и сертификаты;
- `*.db`, `*.sqlite*`, каталоги `archive/`, `data/`, `exports/`, `backups/`;
- выгрузки `*.csv`, `*.tsv`, `*.jsonl`, `*.json`, `*.md`, `*.txt`, `*.html`, `*.pdf`, `*.docx`, `*.xlsx`, `*.sql`, `*.dump`, `*.log` — кроме README, документации, `requirements*.txt` и `watch.example.txt`;
- списки групп `watch*.txt` (кроме `watch.example.txt`);
- `.vcf`, `.eml`, `.mbox` и другие контакты/почтовые выгрузки.

Важно: `.gitignore` не сканирует **содержимое** файлов. Если вписать реальный email в `README.md`, исходник или тест — он всё равно попадёт в git. Для примеров используйте `example.com`/`example.org`; перед коммитом проверяйте:

```bash
git status
git diff --cached
```

Если чувствительный файл уже попал в историю: уберите его из индекса (`git rm --cached`), перевыпустите cookie и очистите историю (`git filter-repo` или BFG). `git add -f` игнорирует `.gitignore`, поэтому не используйте его для личных данных.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `TELEMOST_COOKIE` | — | Cookie напрямую; приоритетнее файлов, но ниже `--env`. |
| `TELEMOST_ENV` | `~/.config/telemost-reader/.env` | Путь к env-файлу; без переменной также проверяется `./.env`. |
| `TELEMOST_WATCH_FILE` | — | Путь к файлу групп для `watch`; без переменной проверяются `./watch.txt` и `~/.config/telemost-reader/watch.txt`. |
| `XDG_DATA_HOME` | `~/.local/share` | База для пути архива по умолчанию. |

Точный порядок поиска cookie — в разделе «Cookie сессии → Приоритет источников».

Глобальные флаги `--db`, `--env`, `--json`, `--color` можно ставить как до, так и после команды.

## Библиотека

```python
import asyncio

from telemost_reader import Store, TelemostClient
from telemost_reader.sync import sync


async def main() -> None:
    async with TelemostClient() as client:
        me = await client.whoami()
        print(me["name"])

        chats = await client.chats()
        group = next(chat for chat in chats if chat.kind == "group")

        messages = await client.history(group.chat_id, limit=50)
        for message in messages:
            print(message.ts, message.author, message.text)

        with Store() as store:
            report = await sync(client, store, days=7)
            print(report.to_dict())


asyncio.run(main())
```

Основные методы `TelemostClient`:

| Метод | Назначение |
|---|---|
| `whoami()` | Профиль пользователя. |
| `chats()` | Список групп и личных диалогов. |
| `history(chat_id, limit=50, before=None)` | Страница сообщений, старые сверху. |
| `history_since(chat_id, since_mcs)` | Вся переписка с момента `since_mcs` с пагинацией. |
| `thread(thread_id)` | Родитель и ответы треда. |
| `active_threads(since_mcs)` | Треды, где была активность. |
| `chat_info(chat_id)` | Метаданные и участники. |
| `search_messages(query, chat_id=None)` | Серверный поиск. |
| `send_message(chat_id, text, important=False)` | Отправить текст; возвращает `SendResult` с `ts_mcs`, `seq_no`, `version`. |
| `delete_message(chat_id, ts_mcs)` | Удалить сообщение по timestamp. |

`Store` — SQLite с FTS5: `upsert_conversation`, `upsert_messages`, `replace_conversation`, `messages`, `search`, `stats`, `prune`. `telemost_reader.export.render` собирает Markdown/JSONL/JSON/CSV из архива.

## Данные для машинного анализа

Каждое сообщение в SQLite хранится в двух видах:

- нормализованные колонки (`ts_mcs`, `author`, `text`, `files`, `important`, `reply_to_ts_mcs`, `thread_id`, …);
- колонка `raw` — исходный `ServerMessage` целиком, со всеми полями, которые вернул API: `ServerMessageInfo`, `ClientMessage`, `ForwardedMessages`, `CustomPayload`, `SeqNo`, `PrevTimestamp` и т. д.

В JSON/JSONL (`read --json`, `export --format json|jsonl`) поле `raw` включено по умолчанию. Из него можно достать служебные поля, которых нет в нормализованном виде:

```sql
select json_extract(raw, '$.ServerMessageInfo.SeqNo') as seq_no,
       json_extract(raw, '$.ClientMessage.Plain.CustomPayload') as custom_payload,
       ts_mcs, author, text
from messages
order by ts_mcs desc;
```

Также в базе есть `reply_to_ts_mcs`, `reply_to_author`, `reply_to_text`, `reply_to_seq`, `reply_to_chat_id` и `reply_to_files` — по ним можно строить дерево или соединять ответ с родителем без разбора JSON.

## Как это устроено

Веб-клиент Телемоста использует два канала с одной сессией:

- HTTP `POST messenger.360.yandex.ru/api/` — поиск, информация о чатах и пользователях;
- Xiva WebSocket `wss://ws.push.yandex.ru` — `whoami` и история сообщений. Кадр упакован в msgpack: `1`, `[service_index, request_id, method]`, 12-байтовый заголовок и JSON.

`telemost-reader` повторяет эти запросы, сопоставляет ответы по `request_id` и нормализует сообщения: текст, вложения, цитаты, пересланные сообщения, системные события, треды. Запись (`send`, `delete_message`) использует тот же сокет и метод `push` с объектом `ClientMessage.Plain`; HTTP API для записи не задействован.

## Ограничения

- Протокол неофициальный и может сломаться после обновления веб-клиента.
- `watch` — это polling, а не push: сообщения появляются с задержкой до `--interval`.
- Серверный поиск (`--remote`) ищет слово только в указанной форме; локальный поиск в архиве ищет префиксы и находит любые формы.
- История доступна только в пределах ваших прав в организации; чаты, которые вам не показывают, сервер не отдаст.
- API может ограничивать частоту запросов; для больших периодов делайте `sync` порциями по чатам.
- `send` отправляет сообщение от вашего имени: ошибка в названии чата или случайный `--yes` виден всем участникам. Для автоматизации используйте `--dry-run` и точный `chat_id`.

## Разработка

```bash
uv sync --extra dev
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Тесты не обращаются к Яндексу: клиент подменяется фейком, а payload'ы собраны в `tests/fixtures.py`.
