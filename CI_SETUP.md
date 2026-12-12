# Шаг 4: GitHub Actions → Docker Hub

По логу локальная проверка успешна: образ 240,1 МБ, контейнер запускается,
инференс совпадает с Python-сервисом, HTTP smoke test пройден. Все 52 теста API
тоже прошли. Два deprecation warning не являются ошибками тестов.

Этот архив добавляет один workflow `.github/workflows/ci.yml`. Код приложения,
Dockerfile и модель менять не нужно. Инструкцию можно оставить в корне проекта.

## Что делает workflow

1. Получает исходники и настраивает Python 3.12 на Linux runner.
2. Проверяет наличие готовой ONNX-модели в Git.
3. Устанавливает зависимости тестов и запускает `test_api.py`.
4. Собирает Docker-образ для linux/amd64.
5. Проверяет размер < 1 000 000 000 байт и платформу.
6. Запускает именно этот образ и проверяет HTTP API через `smoke_test.py`.
7. Если всё успешно и это ветка main, публикует проверенный образ в Docker Hub.
8. Проверяет, что опубликованный образ доступен без авторизации.
9. Удаляет тестовый контейнер и завершает сессию Docker Hub.

Проверки запускаются на push в main, pull request в main и вручную.
Pull request ничего не публикует и не получает секреты Docker Hub.
Ручной запуск публикует образ только при выборе main.

Все тесты и сборка выполняются на runner GitHub. Локальный Docker Desktop
и включённый компьютер для этого не нужны. Образ не собирается второй раз
перед публикацией: тегируется и публикуется уже проверенный образ.

## 1. Подготовить репозиторий на GitHub

Простой вариант — отдельный репозиторий `credit-scoring`, где корень совпадает
с твоей локальной папкой `credit-scoring`. В корне должны находиться:

- `app.py`, `Dockerfile`, `.dockerignore`, `.gitignore`;
- `requirements.txt` и `requirements-dev.txt`;
- `test_api.py` и `smoke_test.py`;
- `models/credit_scoring.onnx` и желательно `models/provenance.json`;
- `examples/request.json`, который читает smoke test;
- `.github/workflows/ci.yml` из этого архива.

Готовую модель нужно закоммитить. Workflow не скачивает и не конвертирует
исходные pickle с HF. Текущий `.gitignore` исключает `models/*.pkl`, но не ONNX.

**Если используешь общий репозиторий HSE:** положи `.github/workflows/ci.yml`
в корень именно Git-репозитория, а в нём исправь `PROJECT_DIR` на путь к сервису,
например `mlops/HW1/credit-scoring`. Остальные относительные пути менять не нужно.
Ветка по умолчанию в примере — main.

**Не путай `.dockerignore` и `.gitignore`:** первый ограничивает контекст Docker,
второй — файлы, попадающие в Git. `.github` может быть исключён из Docker-контекста:
GitHub Actions всё равно читает workflow из Git-репозитория.

## 2. Создать публичный репозиторий образов в Docker Hub

На https://hub.docker.com войди в личный аккаунт и создай репозиторий:

- namespace: твой Docker Hub username;
- repository name: `credit-scoring`;
- visibility: **Public**.

Полный адрес будущего образа: `docker.io/DOCKERHUB_USERNAME/credit-scoring`.
Логины GitHub и Docker Hub могут отличаться. Если выбираешь другое имя
репозитория Docker Hub, измени `IMAGE_REPOSITORY` в YAML.

## 3. Создать Docker Hub Personal Access Token

В Docker Account Settings → Personal access tokens создай токен для GitHub Actions
с правами чтения и записи (Read & Write, либо эквивалентный уровень Write).
Право удаления не нужно. Сохрани токен при создании: он понадобится на следующем шаге.

Токен вводится в GitHub Secrets. Не записывай его в YAML, код, README или чат.

## 4. Добавить два секрета GitHub

Открой GitHub-репозиторий:

Settings → Secrets and variables → Actions → New repository secret.

| Имя | Значение |
|---|---|
| `DOCKERHUB_USERNAME` | Твой логин Docker Hub, без `docker.io/` |
| `DOCKERHUB_TOKEN` | Созданный Docker Hub access token |

Имена должны точно совпадать с YAML. Это Repository secrets, а не файлы проекта.
GitHub использует свой автоматически выдаваемый токен только для чтения исходников;
авторизация в Docker Hub выполняется отдельным Docker Hub token.

## 5. Закоммитить и отправить проект

Если репозиторий уже связан с GitHub, сделай обычные add/commit/push. Например,
из корня Git-репозитория в PowerShell или Git Bash:

```bash
git status
git add .
git diff --cached --stat
git diff --cached --check
git commit -m "Add tested Docker image publishing workflow"
git push
```

Перед коммитом проверь, что `.venv` и `.pkl` не добавились, а ONNX, Dockerfile,
workflow и файлы тестов добавились. Для общего HSE-репозитория выбирай файлы
только этой домашки, если есть другие незакоммиченные изменения.

Если отдельного Git-репозитория ещё нет, сначала выполни
`git rev-parse --show-toplevel`. Если команда показывает родительскую папку,
проект уже находится внутри другого репозитория — используй описанный выше
вариант с `PROJECT_DIR`.

Если команда сообщает, что репозитория нет, создай на GitHub пустой репозиторий
`credit-scoring` (без автоматически добавленных README, license и gitignore),
затем из папки сервиса:

```bash
git init
git add .
git diff --cached --stat
git diff --cached --check
git commit -m "Add credit scoring inference service and CI/CD"
git branch -M main
git remote add origin https://github.com/YOUR_GITHUB_USERNAME/credit-scoring.git
git push -u origin main
```

В URL замени `YOUR_GITHUB_USERNAME`. Авторизацию Git выполняй обычным способом
через Git Credential Manager или уже настроенный SSH; токен Docker Hub для Git не подходит.

## 6. Проверить первый запуск

GitHub-репозиторий → вкладка **Actions** → **Test, build and publish**.

Ожидается зелёный запуск со всеми шагами. После успешной публикации в Summary
будут адреса:

```text
docker.io/DOCKERHUB_USERNAME/credit-scoring:latest
docker.io/DOCKERHUB_USERNAME/credit-scoring:sha-FULL_COMMIT_HASH
```

В GitHub Docker Hub username может маскироваться в логах, поскольку хранится
как secret. Полный адрес ты знаешь из своего namespace и имени репозитория.

`latest` сдвигается при следующей публикации, а тег `sha-...` позволяет указать
конкретную сборку. Для сдачи лучше указать тег конкретного коммита или digest
образа из Docker Hub. Не перезаписывай этот тег вручную.

Если workflow не появился, проверь, что YAML лежит в `.github/workflows` от
корня Git, закоммичен, а push выполнен в main. Его также можно запустить из
Actions → Run workflow, выбрав main.

## 7. Проверить опубликованный образ

На своём компьютере, подставив Docker Hub username:

```powershell
docker pull YOUR_DOCKERHUB_USERNAME/credit-scoring:latest
docker run -d --name credit-scoring-registry -p 127.0.0.1:8002:8000 YOUR_DOCKERHUB_USERNAME/credit-scoring:latest
.\.venv\Scripts\python.exe smoke_test.py --url http://127.0.0.1:8002
docker stop credit-scoring-registry
docker rm credit-scoring-registry
```

Для общего HSE-репозитория smoke test запускай из папки сервиса.
В workflow отдельно проверяется anonymous pull: приватный Docker Hub-репозиторий
не пройдёт этот шаг, даже если авторизация для публикации была успешной.

## Статус

Workflow подготовлен для уже проверенного Dockerfile. YAML проверен утилитой
actionlint v1.7.12: ошибок не найдено. Реальный запуск в GitHub,
публикация и доступность образа появятся только после настройки репозитория,
секретов и первого запуска. У автора этого архива нет доступа к твоим аккаунтам.
