# ДЗ2: бонус за обновление и откат

Обязательная часть уже получила 10/10 в локальном checker. Этот пакет добавляет
только первый бонус: обновление модели и возврат к предыдущему образу. HPA и база
признаков будут следующими этапами.

## Что проверяем

| Где | Основной образ | Образ для обновления |
|---|---|---|
| Docker tag | lexkaurow/credit-scoring:hw2-1 | lexkaurow/credit-scoring:hw2-2 |
| MODEL_VERSION | 1 | 2 |
| Метаданные модели, поле versions | ["1"] | ["2"] |
| Ответ inference, поле model_version | "1" | "2" |

ONNX-файл и его веса одинаковы: проверяем версии развёртывания модели. Номер
версии в образе задаётся через ARG MODEL_VERSION и сохраняется через ENV.
Приложение уже читает эту переменную из окружения.

Deployment остаётся на hw2-1. В check.yaml параметр updateImage указывает hw2-2.
Checker сможет обновить Deployment, сравнить метаданные, откатить Deployment и
повторно сравнить метаданные. MODEL_VERSION в Deployment/ConfigMap не добавляем:
для этого сценария версия поступает из настроек самого Docker-образа.

## 1. Сохранить пройденный вариант

Перед распаковкой пакета, в Git Bash, в папке проекта:

```bash
git branch --show-current
git status --short
git branch hw2-required-10
```

Текущая ветка должна быть hw2. Ветка hw2-required-10 сохраняет текущий коммит
с обязательной частью. Создавай её один раз. Если она уже существует, повторять
создание не требуется. Если есть свои незакоммиченные правки отслеживаемых файлов,
сначала сохрани их; не перезаписывай их файлами пакета.

Распакуй содержимое архива прямо в папку credit-scoring с заменой файлов.
Пять существующих файлов обновляются: Dockerfile, .github/workflows/ci.yml,
smoke_test.py, check.yaml, .gitignore. Два файла новые: test_update.py и эта инструкция.

Старый hw2-1 в Docker Hub не пересобираем и не перетегируем. Workflow теперь
публикует только hw2-2 и отдельный hw2-sha-<commit> для нового коммита.

## 2. Проверить Python

В PowerShell:

```powershell
Set-Location 'C:\Users\JetGame\Desktop\hse\mlops\HW1\credit-scoring'
.\.venv\Scripts\python.exe -m pytest -q
```

Ожидается 57 passed. Новые зависимости не нужны.

## 3. Опубликовать вторую версию через CI

В Git Bash:

```bash
git add Dockerfile .github/workflows/ci.yml smoke_test.py check.yaml .gitignore test_update.py HW2_BONUS_UPDATE.md
git diff --cached --check
git diff --cached --stat
git commit -m "Add model version 2 for update and rollback checks"
git push origin hw2
```

На https://github.com/lexbrown/credit-scoring/actions дождись зелёного workflow.
Он собирает контейнер с --build-arg MODEL_VERSION=2 и выполняет smoke_test.py
с --model-version 2: проверяются метаданные, обычный inference, версионированный
inference и отказ обращения к отсутствующей версии. Тесты исходного кода при этом
работают с настройками по умолчанию, поэтому BUILD_MODEL_VERSION и MODEL_VERSION
в workflow разделены.

При ошибке workflow остановись и сохрани вывод упавшего шага.

После успешного workflow, в PowerShell:

```powershell
docker pull docker.io/lexkaurow/credit-scoring:hw2-2
docker image inspect docker.io/lexkaurow/credit-scoring:hw2-2 --format '{{json .Config.Env}}'
```

В окружении образа ожидается MODEL_VERSION=2. Два образа должны оставаться
публичными и доступными для скачивания.

## 4. Пробный прогон checker

В PowerShell:

```powershell
Set-Location 'C:\Users\JetGame\Desktop\hse\mlops\HW1\credit-scoring'
$env:Path = "$env:LOCALAPPDATA\hse-mlops-tools;$env:Path"
kubectl config use-context kind-mlops-hw2
Get-Content .\check.yaml
```

Ожидаем:

```yaml
transport: http
port: 8000
request: examples/request.json
updateImage: docker.io/lexkaurow/credit-scoring:hw2-2
```

Перед запуском установи кодировку консоли для вывода внешней программы:

```powershell
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding

.\hw2-windows-amd64.exe -manifests -no-upload 2>&1 |
    Tee-Object -FilePath .\hw2-checker-update.log
```

Checker сам создаёт временный namespace, обновляет образ и проверяет откат.
Существующий namespace hw2-dev менять или удалять не нужно. Port-forward для
этого запуска не требуется. Контекст должен оставаться kind-mlops-hw2, Docker
Desktop и кластер должны работать.

Целевой результат — прежние пять обязательных PASS и update PASS 1/1, то есть
11/13. Database и HPA пока должны быть SKIP. Это ожидаемый результат, а не
подтверждённая оценка: подтвердить его должен реальный Windows-checker.

В Windows PowerShell Tee-Object может по-прежнему оформлять некоторые записи
stderr как NativeCommandError. Проверяй итоговый JSON с полями score, stage и
checks: на предыдущем прогоне такие служебные строки не означали провал теста.
Флаг -no-upload сохраняет локальный режим без отправки результата в S3.

Пришли hw2-checker-update.log и итоговый JSON. До подтверждения 11/13 не меняем
основной образ и не добавляем HPA/базу в этот набор манифестов.

## Что проверено при подготовке

- 57 тестов Python пройдены, pip check успешен.
- Workflow прошёл actionlint.
- Реальный HTTP-сервер проверен последовательно с MODEL_VERSION=1, 2, 1;
  метаданные и inference меняют версию, все HTTP smoke-проверки проходят.
- Для HTTP-проверки использовался тот же ONNX из отдельной папки с файлом,
  доступным только на чтение; Windows, Docker и настоящий PVC здесь не запускались.
- Сборку Docker выполняет GitHub Actions. Оценку обновления и отката подтверждает
  только checker на твоём кластере.

Документация:

- https://docs.docker.com/build/building/variables/
- https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
- https://learn.microsoft.com/en-us/dotnet/api/system.console.outputencoding
