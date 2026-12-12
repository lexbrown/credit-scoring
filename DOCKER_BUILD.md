# Сборка и локальная проверка Docker-образа

Добавь `Dockerfile` и `.dockerignore` из этого архива в существующую папку
`credit-scoring`, рядом с `app.py` и `requirements.txt`. Остальные файлы проекта
заменять не нужно. Dockerfile должен называться именно `Dockerfile`, без `.txt`.

В образ копируются код сервиса и уже подготовленная ONNX-модель. Устанавливаются
зависимости из `requirements.txt`. Локальная `.venv`, исходные pickle,
scikit-learn для подготовки, тесты и примеры в образ не копируются.

Команды ниже — PowerShell, текущая папка — корень проекта `credit-scoring`.
Используем Linux-контейнеры и архитектуру `linux/amd64` для обычного сервера x86-64.
Для сервера другой архитектуры целевую платформу нужно выбрать соответственно.

## 1. Проверить Docker и модель

Запусти Docker Desktop, дождись готовности Engine и выполни:

```powershell
docker version
docker info --format '{{.OSType}}'
Test-Path .\models\credit_scoring.onnx
```

`docker version` должен показать Client и Server, тип ОС Engine — `linux`,
проверка файла — `True`.

Если файла модели нет, выполни уже знакомый шаг подготовки:

```powershell
.\.venv\Scripts\python.exe prepare_model.py
```

## 2. Собрать образ

```powershell
docker build --platform linux/amd64 -t credit-scoring:local .
```

Точка — текущая папка, то есть build context. `credit-scoring:local` — имя и тег
локального образа. Активация `.venv` для Docker не нужна: зависимости устанавливаются
внутри Linux-образа. Интернет нужен для базового образа и пакетов; HF при сборке
не вызывается, модель берётся из `models/credit_scoring.onnx`.

## 3. Проверить размер и платформу

```powershell
docker image ls credit-scoring
docker image inspect credit-scoring:local --format '{{.Os}}/{{.Architecture}} {{.Size}} bytes'
```

Ожидаемая платформа — `linux/amd64`. Размер образа нужно измерить после сборки,
а не выводить из размера модели. Для консервативной проверки лимита < 1 GB:

```powershell
$imageBytes = [int64](docker image inspect credit-scoring:local --format '{{.Size}}')
if ($imageBytes -ge 1000000000) { throw "Image is not smaller than 1 GB" }
"Image size: {0:N1} MB" -f ($imageBytes / 1000000)
```

## 4. Запустить контейнер

```powershell
docker run -d --name credit-scoring-test --cpus=4 --memory=16g -p 127.0.0.1:8001:8000 credit-scoring:local
```

На компьютере используем порт 8001, внутри контейнера — 8000. Так ранее запущенный
Python-сервис на 8000 не мешает проверке контейнера. `--cpus` и `--memory` задают
ограничения контейнера; доступные ресурсы Docker Desktop могут быть меньше.
Том с моделью или проектом не нужен: необходимые файлы уже включены в образ.

```powershell
docker logs credit-scoring-test
Invoke-RestMethod http://127.0.0.1:8001/v2/health/ready
```

В логах должны появиться `Application startup complete` и адрес `0.0.0.0:8000`.
Health-запрос должен завершиться успешно. Встроенный Docker healthcheck
периодически вызывает тот же endpoint внутри контейнера:

```powershell
docker inspect credit-scoring-test --format '{{.State.Health.Status}}'
```

Сначала статус может быть `starting`; после успешной проверки ожидается `healthy`.

## 5. Проверить обычный инференс

В том же PowerShell, где есть `$body` из предыдущего ручного теста, отправь его
на новый порт:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8001/v2/models/credit-scoring/infer' -Method Post -ContentType 'application/json' -Body $body | ConvertTo-Json -Depth 10
```

Если терминал новый и `$body` ещё не задан, выполни сначала:

```powershell
$body = @{
    id = 'docker-manual-test'
    inputs = @(@{
        name = 'features'
        shape = @(1, 8)
        datatype = 'FP32'
        data = @(1, 1, 0, 3000000, 8000000, 10, 650, 12000000)
    })
} | ConvertTo-Json -Depth 5
```

На тех же данных ожидается совпадение с Python-сервисом: вероятности около
`[0.04863889, 0.95136112]` и метка `[1]`.

## 6. Запустить существующий HTTP smoke test против контейнера

```powershell
.\.venv\Scripts\python.exe smoke_test.py --url http://127.0.0.1:8001
```

Здесь скрипт работает на компьютере, а запросы обрабатывает сервис внутри
контейнера. Ожидаемая последняя строка: `All HTTP smoke checks passed.`

Остановить и удалить только этот тестовый контейнер:

```powershell
docker stop credit-scoring-test
docker rm credit-scoring-test
```

Образ `credit-scoring:local` останется. При повторной проверке запускай его
командой из шага 4. После изменения кода или модели повтори сборку и пересоздай
контейнер: уже запущенный контейнер сам на новую версию образа не переключится.

## Статус проверки

Dockerfile подготовлен по существующему сервису. Docker Engine в среде подготовки
отсутствует: фактическая сборка, итоговый размер, healthcheck и инференс контейнера
должны быть проверены приведёнными командами на твоём компьютере.

Следующий этап после успешной локальной проверки — публикация в публичный
registry и автоматизация сборки через GitHub Actions.
