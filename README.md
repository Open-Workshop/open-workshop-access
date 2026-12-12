# open-workshop-access

Сервис расчёта прав доступа для Open Workshop.

Он не хранит долговременное состояние сессии и не ходит напрямую в базы manager. Вместо этого сервис:

1. принимает запросы от клиента,
2. по кукам `accessToken` и `refreshToken` запрашивает у manager доверенный статический контекст,
3. собирает и возвращает контракт прав для конкретной ручки.

Ответы manager callback кэшируются в памяти на короткий TTL. Одновременные
одинаковые callback-запросы склеиваются: если первый запрос уже летит в
manager, остальные ждут тот же результат.

Сервис нужен для того, чтобы логика принятия решений по доступу жила отдельно от основного manager-репозитория и возвращала единый, явный ответ с полями:

- `value`
- `reason`
- `reason_code`

## Что внутри

- HTTP API на `FastAPI`
- доверенный callback в manager для получения статичного контекста
- короткий in-memory cache callback-ответов manager
- расчёт динамических прав:
  - mute
  - cooldown на смену никнейма
  - cooldown на смену пароля
  - публикация модов
  - редактирование модов
  - управление авторами
  - удаление модов
  - доступ к закрытым данным профиля

Текущая структура сервиса:

```text
src/
  open_workshop_access/
    __init__.py
    app.py
    manager_client.py
    settings.py
    contracts/
      requests.py
      responses.py
      state.py
    routers/
      catalog.py
      context.py
      mods.py
      profile.py
tests/
  test_endpoints.py
```

Смысл структуры:

- `open_workshop_access/__init__.py`
  Публичная точка входа пакета. Экспортирует `app` для запуска через `granian`.

- `open_workshop_access/app.py`
  Создание `FastAPI`-приложения и подключение роутеров.

- `open_workshop_access/manager_client.py`
  Доверенный запрос в manager за статичным контекстом.

- `open_workshop_access/contracts/*`
  Явные схемы запросов, ответов и состояния контекста.

- `open_workshop_access/routers/*`
  Роутеры по предметным зонам, без смешивания всех ручек в одном файле.

## Как сервис авторизуется

Публичные ручки `access` не требуют сервисного токена.

Единственный токен, который использует сам `access`, это:

- `ACCESS_CALLBACK_TOKEN`
  Используется access -> manager callback. Передаётся в заголовке `Authorization: Bearer ...`.

Пользовательские токены в body не передаются.

Пара сессионных токенов всегда едет как куки:

- `accessToken`
- `refreshToken`

Именно их access пробрасывает дальше в manager callback, когда нужно получить статичный контекст текущего пользователя.

## Переменные окружения

Сервис читает только переменные окружения.

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `MANAGER_URL` | `http://127.0.0.1:7776` | Базовый URL manager для trusted callback без path-prefix |
| `ACCESS_CALLBACK_TOKEN` | `""` | Токен, которым access подписывает callback-запросы в manager |
| `REQUEST_TIMEOUT_SECONDS` | `30` | Таймаут callback-запроса к manager |
| `MANAGER_CONTEXT_CACHE_TTL_SECONDS` | `1.0` | TTL in-memory кэша ответов manager callback; `0` отключает кэш |
| `LOG_LEVEL` | `INFO` | Уровень логирования |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | не задан | OTLP/gRPC адрес для трасс; без него трассировка выключена |
| `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` | не задан | OTLP/HTTP URL приёмника логов, включая `/v1/logs` |
| `OTEL_SERVICE_NAME` | `open-workshop-access` | Имя сервиса в телеметрии |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | `production` | Окружение сервиса в телеметрии |

Экспорт логов включается отдельно от трасс и сохраняет их связь с активным
trace/span. Обычный вывод логов сохраняется. Если его уже собирает отдельный
агент, настройте один путь доставки, чтобы не получить дубликаты в Elastic.

## Установка

```bash
python3.12 -m venv venv
./venv/bin/pip install -r requirements.lock
```

Для обновления зависимостей под Python 3.12 используйте `uv pip compile requirements.txt --python-version 3.12 --output-file requirements.lock`, затем запустите тесты.

## Запуск

Пример локального запуска:

```bash
export MANAGER_URL="http://127.0.0.1:7776"
export ACCESS_CALLBACK_TOKEN="dev-callback-token"

./venv/bin/granian --interface asgi --host 127.0.0.1 --port 8080 --working-dir src open_workshop_access:app
```

Swagger доступен по корню сервиса:

```text
GET /
```

## Контракт взаимодействия с manager

### Вход в access

Входящие ручки `access` анонимны.

При пользовательском сценарии сервис использует только куки `accessToken` и `refreshToken`.

### Callback в manager

Для получения статического контекста access вызывает manager:

```text
POST {MANAGER_URL}/internal/access/context
```

С этим запросом отправляются:

- заголовок `Authorization: Bearer <ACCESS_CALLBACK_TOKEN>`
- куки `accessToken` и `refreshToken`, если они были в исходном запросе
- body только с `mods_ids`/`modpacks_ids`, если access дополнительно запрашивает данные по модам или модпакам

Это важно: access не тащит в body лишние поля “на всякий случай”.

Callback-ответы manager кэшируются per-process по точному ключу:
`accessToken`, `refreshToken`, `mods_ids`, `modpacks_ids`. TTL задаётся через
`MANAGER_CONTEXT_CACHE_TTL_SECONDS` и по умолчанию равен `1.0` секунды.
Пока первый запрос с таким ключом выполняется, остальные запросы с тем же
ключом ждут его результат вместо нового обращения в manager.

## Ручки

Ниже перечислены основные endpoint-ы access и минимальные входные контракты.

### `POST /context`

Возвращает текущий контекст доступа активной сессии.

Ручка не принимает body и всегда работает по активным кукам `accessToken` и `refreshToken`.
Сервисный токен для неё не нужен.

В ответе отдаются только безопасные поля контекста сессии, без сырых
булевых прав уровня manager. Публичные ответы собираются из явного
whitelist-снимка, а `owner_id` возвращается как идентификатор активной
сессии, а не как право доступа.

Она нужна manager'у, когда требуется получить актуальный snapshot прав текущего пользователя без передачи отдельного идентификатора.

### `PUT /mod`

Возвращает права на создание мода.

Ответ содержит два независимых права:

- `add` - обычная публикация мода
- `anonymous_add` - публикация мода без автора

Body не требуется.

### `POST /mod/{mod_id}`

Возвращает права для конкретного мода.

Body:

```json
{
  "author_id": 15,
  "mode": false
}
```

Эти поля нужны только для сценария изменения авторов мода.

### `POST /mods`

Пакетная проверка доступа к модам.

За один запрос можно передать не более 1024 ID (включая повторы); более длинный
список отклоняется с HTTP 422 до обращения к manager. Повторные ID в допустимом
запросе обрабатываются один раз; отсутствующие в контексте ID остаются в ответе
с отказом в доступе. То же ограничение действует для `POST /modpacks`.
Клиентам с более длинным списком нужно разбить его на несколько запросов и
считать проверку неудачной, если хотя бы один пакет завершился ошибкой.

Body:

```json
{
  "mods_ids": [1, 2, 3]
}
```

Необязательные поля:

- `author_id` - если нужно точно рассчитать права на управление авторами.
- `mode` - режим изменения авторов, как в `POST /mod/{mod_id}`.

Ответ - объект вида `id -> fullstatus`, где значение для каждого ID совпадает со статусом из `POST /mod/{mod_id}`.

Публичный ответ `access` не включает исходные статические права из manager;
наружу уходят только вычисленные права с `value`, `reason` и `reason_code`.

Пример:

```json
{
  "1": {
    "info": {
      "value": true,
      "reason": "Мод доступен для просмотра",
      "reason_code": "public"
    },
    "catalog": {
      "value": true,
      "reason": "Мод можно показывать в каталоге",
      "reason_code": "catalog"
    },
    "edit": {
      "title": {
        "value": true,
        "reason": "Можно редактировать свой мод",
        "reason_code": "edit"
      }
    },
    "delete": {
      "value": true,
      "reason": "Можно удалить мод",
      "reason_code": "delete"
    },
    "download": {
      "value": true,
      "reason": "Мод можно скачать",
      "reason_code": "public"
    }
  }
}
```

Проверка идёт по активной сессии, а `mods_ids` нужен только чтобы вернуть статусы по конкретному набору модов.

### `PATCH /tags`

Возвращает CRUD-права для тегов.

Body не требуется.

### `PATCH /genres`

Возвращает CRUD-права для жанров.

Body не требуется.

### `PUT /game`

Возвращает право на добавление игры.

Body не требуется.

### `POST /game/{game_id}`

Возвращает права на редактирование и удаление игры.

Body не требуется.

### `POST /profile/{profile_id}`

Возвращает права для профиля:

- просмотр скрытых метаданных
- редактирование никнейма
- редактирование описания
- редактирование аватара
- выдача мута
- смена пароля
- редактирование прав
- голосование за репутацию
- комментарии
- реакции
- удаление собственного профиля

Body не требуется.

## Пример запроса

```bash
curl -X POST "http://127.0.0.1:8080/profile/7" \
  -H "Authorization: Bearer dev-access-token" \
  -H "Content-Type: application/json" \
  -H "Cookie: accessToken=...; refreshToken=..." \
  -d '{}'
```

## Тесты

В репозитории есть endpoint-тесты ручек access:

- проверка `Authorization`
- `context`
- `mod add`
- `mod`
- `mods`
- `tags`
- `genres`
- `game add`
- `game`
- `profile`

Тесты запускаются через стандартный `unittest`:

```bash
./venv/bin/python -m unittest discover -s tests -v
```

Дополнительно можно проверить синтаксис:

```bash
./venv/bin/python -m compileall -q src tests
```

## Что важно не ломать

- пользовательские токены передаются куками, а не через body
- access не должен знать про базы manager напрямую
- ручка должна возвращать свой явный контракт, а не выбрасывать решение наружу через исключения
- если право запрещено, причина должна возвращаться в `reason` и `reason_code`
- сервис запускается через `granian`, отдельный `main.py` больше не нужен
