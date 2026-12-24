# ДЗ2: шаги 1–4 на Windows

Пакет подготовлен по текущему коду `lexbrown/credit-scoring`, коммит
`f95a8a354ae34472823a34330f246ea385a495b7`.

Здесь выполняются только подготовка ветки, создание локального кластера,
изменение сервиса и подготовка манифестов. Сборка и публикация HW2-образа — шаг 5;
развёртывание приложения и официальный checker — следующие этапы.

Все команды ниже — **Windows PowerShell**. Docker Desktop должен работать
в режиме Linux containers. Папка проекта:

```powershell
Set-Location 'C:\Users\JetGame\Desktop\hse\mlops\HW1\credit-scoring'
```

Выполняй блоки последовательно. При ошибке остановись на этом блоке и сохрани
его вывод. Не выполняй последующие команды, чтобы не смешивать причины ошибок.

## Шаг 1. Зафиксировать ДЗ1 и перейти на ветку hw2

До замены файлов из пакета:

```powershell
git status
git branch --show-current
git remote -v
```

Если есть изменения, сначала сохрани их отдельным коммитом. Проверь список
перед добавлением: бинарник checker, `.venv` и исходные pickle не нужны в Git.
Не применяй `git reset --hard` или `git clean`.

На чистом рабочем дереве:

```powershell
git switch main
git pull --ff-only
git branch hw1-final
git switch -c hw2
git branch --show-current
```

Ожидается `hw2`. `hw1-final` — локальная ветка со снимком ДЗ1. Если ты уже
создал одну из этих веток раньше, не создавай её повторно: используй существующую
после проверки её состояния.

Распакуй содержимое архива с файлами HW2 прямо в папку `credit-scoring`, согласившись
на замену трёх существующих файлов. Не создавай вложенную `credit-scoring`.

Изменены:

- `app.py`: настройки модели из окружения и ожидание модели на PVC;
- `.github/workflows/ci.yml`: работа на ветке hw2 и публикация только HW2-тегов;
- `.gitignore`: исключение бинарников checker;
- остальные файлы пакета — новые.

В текущем пакете не меняются Dockerfile, зависимости и ONNX-файл.
До шага 5 не выполняй `git push`: новый workflow будет собирать и публиковать
образы после push в hw2. Его теги — `hw2-1` и `hw2-sha-<commit>`;
публикаций в `:1` и `:latest` в нём нет.

## Шаг 2. Подготовить локальный кластер

Проверь Docker:

```powershell
docker version
docker info --format '{{.OSType}}'
```

Должны быть Client и Server, тип ОС — `linux`. Встроенный Kubernetes Docker
Desktop включать не требуется: для этого задания создаём kind-кластер.

Установи отдельные официальные бинарники kind v0.33.0 и kubectl v1.35.8:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup_hw2_tools.ps1
$env:Path = "$env:LOCALAPPDATA\hse-mlops-tools;$env:Path"
kind version
kubectl version --client
```

Скрипт скачивает бинарники в `%LOCALAPPDATA%\hse-mlops-tools`, проверяет SHA256
по опубликованным контрольным суммам и не меняет системный PATH. В каждой новой
сессии PowerShell повторяй строку изменения `$env:Path` перед использованием
этих бинарников. ExecutionPolicy Bypass действует только для данного процесса
PowerShell и не меняет настройки политики в системе.

Проверь существующие kind-кластеры:

```powershell
kind get clusters
```

Если `mlops-hw2` ещё нет, создай его:

```powershell
kind create cluster --name mlops-hw2 --config .\kind-hw2.yaml --wait 180s
```

Используется один узел с закреплённым образом Kubernetes v1.35.8. Первый запуск
скачивает образ узла и может занять несколько минут. Уже существующие кластеры
не удаляй. Если `mlops-hw2` уже есть, пропусти create и проверь его состояние.

```powershell
kubectl config use-context kind-mlops-hw2
kubectl cluster-info
kubectl get nodes
kubectl get storageclass
kubectl auth can-i '*' '*' --all-namespaces
```

Ожидается:

- текущий контекст `kind-mlops-hw2`;
- узел `mlops-hw2-control-plane` со статусом Ready;
- StorageClass `standard` с отметкой default;
- ответ `yes` на проверку прав.

## Шаг 3. Проверить изменённый сервис

Теперь `app.py` читает MODEL_NAME, MODEL_PATH и необязательный MODEL_VERSION
из окружения. Если параметры не заданы, остаются прежние локальные значения.

В Kubernetes MODEL_PATH будет `/models/credit_scoring.onnx`. Если этого файла
ещё нет, сервер работает и отвечает на liveness, а readiness и inference
возвращают 503. Файл появится после выполнения Job. Сервис повторит загрузку,
проверит ONNX, выполнит пробное вычисление и только затем станет Ready.
Загрузка выполняется в фоновом потоке, поэтому ожидание PVC не блокирует HTTP.
Повреждённая модель не переводит сервис в Ready. Метаданные доступны и во время
ожидания файла, но запросы inference требуют готовой модели.

Проверь код в уже существующей `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Ожидается 55 passed. Предупреждения об устаревающих API зависимостей допустимы.
Включены прежние 52 проверки и три новых проверки HW2: настройки из окружения,
появление файла на томе и повреждённый файл.

Если `.venv` отсутствует, сначала создай её через Python 3.12. Для этих тестов
нужен существующий `models/credit_scoring.onnx`; он уже входит в проект ДЗ1.

## Шаг 4. Проверить манифесты без развёртывания

| Файл | Ресурс и назначение |
|---|---|
| k8s/configmap.yaml | inference-config: MODEL_NAME и MODEL_PATH |
| k8s/pvc.yaml | inference-data: 128Mi, ReadWriteOnce, StorageClass по умолчанию |
| k8s/job.yaml | model-download: скачивание ONNX на PVC и проверка SHA256 |
| k8s/deployment.yaml | inference: две реплики, ресурсы, probes и readOnly mount |
| k8s/service.yaml | inference: ClusterIP на порту 8000 |

Job скачивает исходный ONNX из фиксированного коммита нашего публичного GitHub.
Существующий файл с правильной контрольной суммой используется повторно.
Скачанный файл сначала пишется во временный файл, затем атомарно переименовывается.
Обе реплики читают модель исключительно по MODEL_PATH из ConfigMap. При отсутствии
файла на PVC приложение не подменяет его встроенной копией из Docker-образа.

Для одноузлового kind PVC с ReadWriteOnce допускает несколько Pod на одном узле.
В Deployment подключение тома явно readOnly. Для распределённого многоузлового
кластера понадобится подходящее общее хранилище; текущие манифесты рассчитаны
на наш локальный одноузловой стенд.

Namespace не зафиксирован: впоследствии checker создаст временный namespace сам.
В k8s/ находятся только пять манифестов. Файл настройки kind находится в корне,
а не в k8s/, чтобы checker не попытался применить его как ресурс приложения.

Проверка с использованием схемы и discovery текущего кластера, без создания ресурсов:

```powershell
kubectl apply --dry-run=client -f .\k8s\
```

Ожидается пять сообщений с пометкой dry run. Это проверка формата; она не проверяет
скачивание образа, работу PVC или доступность GitHub из Pod.

В Deployment указан будущий образ `docker.io/lexkaurow/credit-scoring:hw2-1`.
Его ещё предстоит собрать и опубликовать на шаге 5. Поэтому сейчас не запускай
обычный `kubectl apply -f k8s/` и не запускай checker.

Посмотри итоговый список изменений:

```powershell
git status --short
git diff --stat
```

В корневом `check.yaml` уже подготовлены transport=http, port=8000 и путь
`examples/request.json`; это заготовка для последующей проверки.

## Что прислать после шагов 1–4

Вывод `git branch --show-current`, `kubectl get nodes`, `kubectl get storageclass`,
`pytest -q`, `kubectl apply --dry-run=client -f k8s/` и `git status --short`.

## Проверки пакета в среде подготовки

- 55 тестов Python пройдены на Linux/Python 3.12.
- Зависимости прошли `pip check`.
- Пять манифестов прошли проверку по строгим JSON-схемам Kubernetes 1.35.
- Workflow прошёл `actionlint`; публикация ограничена HW2-тегами.
- Код Job действительно скачал модель, проверил SHA256 и при повторном
  запуске использовал существующий файл без перезаписи. Проверка выполнялась
  в обычной временной папке, а не на настоящем PVC.
- Windows PowerShell, Docker Desktop и настоящий Kubernetes-кластер в этой
  среде не запускались: соответствующие проверки выполняем на твоём компьютере.
