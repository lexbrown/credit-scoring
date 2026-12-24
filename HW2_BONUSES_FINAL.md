# ДЗ2: база признаков и HPA, целевой результат 13/13

Обязательная часть и update/rollback уже получили 11/13. Этот пакет добавляет
оставшиеся два бонуса и готовит единый прогон. Подтверждённый результат 13/13
появится только после запуска преподавательского checker на твоём кластере.

## Что добавлено

- Redis Deployment/Service `feature-db`, Secret `inference-db` и seed Job.
- Режим inference по `customer_id`: актуальные признаки берутся из Redis.
- HPA `inference`: CPU 50% от requests, от двух до трёх реплик, scale-down
  stabilizationWindowSeconds=60. CPU requests остаются 100m на реплику.
- Metrics Server v0.8.1 в `infra/`, отдельно от манифестов приложения в `k8s/`.
- Два новых образа одинакового кода: hw2-3 с MODEL_VERSION=1, hw2-4 с версией 2.
  Старые hw2-1 и hw2-2 не перезаписываются.
- CI проверяет оба контейнера с настоящим Redis: предсказание до и после
  изменения признаков должно измениться с label [1] на [0].

У клиента 1001 восемь признаков в порядке из ONNX:
no_of_dependents, education, self_employed, income_annum, loan_amount,
loan_term, cibil_score, Assets. Векторы хранятся в examples/feature-rows.json.
Модель, scaler в ONNX и Python-зависимости не меняются.

Пароль в Secret предназначен только для этой одноразовой учебной базы. И база,
и приложение, и seed Job получают его через secretKeyRef. Клиент Redis использует
стандартную библиотеку Python и ограниченный адаптер RESP2; новые pip-пакеты не нужны.

## 1. Сохранить пройденный вариант и распаковать пакет

Git Bash, папка credit-scoring:

```bash
git branch --show-current
git status --short
git branch hw2-update-11
```

Рабочая ветка должна быть hw2. Ветка hw2-update-11 сохраняет текущий коммит.
Создавай её один раз. Перед заменой файлов сохрани собственные незакоммиченные
правки отслеживаемых файлов, если они есть.

Распакуй содержимое архива прямо в credit-scoring с заменой файлов, без вложенной
папки проекта. В пакете только новые и изменённые файлы; виртуальное окружение,
модель и неизменённые манифесты остаются на месте.

## 2. Проверить Python

PowerShell:

```powershell
Set-Location 'C:\Users\JetGame\Desktop\hse\mlops\HW1\credit-scoring'
.\.venv\Scripts\python.exe -m pytest -q
```

На Windows без отдельного redis-server ожидаются 75 passed, 2 skipped.
Пропущены две проверки с настоящим локальным Redis: контейнерную проверку Redis
для обеих версий выполняет GitHub Actions. Если совместимый redis-server
установлен и доступен в PATH, ожидаются 77 passed. FAIL быть не должно.

## 3. Установить метрики для HPA

PowerShell:

```powershell
$env:Path = "$env:LOCALAPPDATA\hse-mlops-tools;$env:Path"
kubectl config use-context kind-mlops-hw2
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup_hw2_metrics.ps1
kubectl top nodes
kubectl -n kube-system get pods -l k8s-app=metrics-server
```

Скрипт проверяет имя контекста и применяет закреплённый upstream Metrics Server
v0.8.1. Он читает публичный сертификат kubelet из локального контейнера узла,
настраивает доверие к нему и разрешение имени узла в Pod. Проверка TLS остаётся
включённой. Приватные ключи не читаются. Эта настройка рассчитана на наш
одноузловой kind; её инфраструктурные объекты остаются вне папки k8s/.

Ожидается числовой вывод CPU/MEMORY и Pod Metrics Server 1/1 Running. Если сразу
после установки `kubectl top nodes` сообщает, что метрики ещё недоступны, подожди
15–30 секунд и повтори эту команду. Если метрик по-прежнему нет, сохрани вывод:

```powershell
kubectl -n kube-system logs deployment/metrics-server --tail=80
kubectl get apiservice v1beta1.metrics.k8s.io
```

Metrics Server ставится один раз на кластер. В k8s/ его не добавляем: checker
применяет эту папку в своём временном namespace, а Metrics Server нужен на уровне кластера.

## 4. Опубликовать оба финальных образа

Git Bash:

```bash
git add app.py feature_store.py seed_features.py Dockerfile .dockerignore smoke_test.py
git add .github/workflows/ci.yml check.yaml k8s/ infra/ setup_hw2_metrics.ps1
git add examples/feature-rows.json examples/feature-request.json test_database.py
git add README.md HW2_BONUSES_FINAL.md
git diff --cached --check
git diff --cached --stat
git commit -m "Add Redis feature inference and CPU autoscaling"
git push origin hw2
```

На https://github.com/lexbrown/credit-scoring/actions дождись зелёного workflow.
Теперь там две matrix-задачи — для hw2-3 и hw2-4. Обе должны пройти.
Каждая собирает свой контейнер и проверяет его вместе с настоящим Redis,
включая реальное изменение label [1] -> [0]. Только затем образ публикуется.

PowerShell, после успешного CI:

```powershell
docker pull docker.io/lexkaurow/credit-scoring:hw2-3
docker pull docker.io/lexkaurow/credit-scoring:hw2-4
kubectl apply --dry-run=client -f .\k8s\
```

Ожидаются успешные pull и десять ресурсов dry-run. В Deployment основной образ
hw2-3, в check.yaml updateImage=hw2-4. Оба содержат поддержку Redis, поэтому
проверка обновления и отката не лишает сервис доступа к признакам.

## 5. Проверить развёртывание в нашем hw2-dev

PowerShell:

```powershell
kubectl -n hw2-dev apply -f .\k8s\
kubectl -n hw2-dev rollout status deployment/feature-db --timeout=180s
kubectl -n hw2-dev wait --for=condition=complete job/feature-db-seed --timeout=240s
kubectl -n hw2-dev rollout status deployment/inference --timeout=300s
kubectl -n hw2-dev get deployments,pods,jobs,hpa
kubectl -n hw2-dev top pods
```

Ожидаем две готовые реплики inference в покое, одну готовую реплику Redis,
успешный seed Job и числовые метрики. HPA должен показывать MINPODS=2,
MAXPODS=3 и CPU target 50%. Первое время TARGETS может быть <unknown> до
первого измерения: подожди 30 секунд и проверь снова. Сохраняющийся <unknown>
нужно разобрать через `kubectl -n hw2-dev describe hpa inference`.

Наличие HPA не означает, что он уже проверен под нагрузкой: это сделает checker.
После нагрузки HPA возвращается к двум репликам с задержкой из-за сбора метрик
и окна стабилизации 60 секунд.

Если хочется сбросить учебную запись в hw2-dev в начальное состояние:

```powershell
kubectl -n hw2-dev exec deployment/inference -- python seed_features.py --state before
```

Это касается только нашей тестовой записи. Во временном namespace checker
создаст отдельный Redis и заполнит его через отдельный seed Job.

## 6. Общий прогон без отправки

PowerShell:

```powershell
Get-Content .\check.yaml
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding

.\hw2-windows-amd64.exe -manifests -no-upload 2>&1 |
    Tee-Object -FilePath .\hw2-checker-final.log
```

Запускаем из корня проекта в контексте kind-mlops-hw2. Docker Desktop должен
работать. Port-forward и заранее открытые порты не нужны. Временный namespace
создаёт сам checker; hw2-dev удалять не требуется.

Целевой итог — все восемь проверок PASS и 13/13. Проверка HPA может занять
несколько минут: дождись завершения и строки PowerShell, не прерывай прогон
из-за ожидания изменения числа реплик.

Если результат меньше 13, пришли hw2-checker-final.log и итоговый JSON. До
разбора результата не нужно повторно отправлять отчёт или менять параметры
наугад. Это локальный прогон: -no-upload не отправляет результат в S3.

## Что проверено при подготовке

- 77 Python-тестов на Linux, включая настоящий Redis 7.4.7; pip check успешен.
- Обычный HTTP inference и запросы по customer_id проверены на настоящем
  Uvicorn/Redis, в том числе с точной командой mutate из check.yaml.
- При MODEL_VERSION 1, 2 и снова 1 изменение записи каждый раз меняло label
  [1] на [0]. Модель читалась из отдельной папки с файлом только для чтения.
- Десять манифестов прошли строгие JSON-схемы Kubernetes 1.35.
- Workflow прошёл actionlint.
- Docker Desktop, Windows PowerShell, Metrics Server и само масштабирование
  Kubernetes в среде подготовки не запускались. Их проверяем на твоём компьютере;
  финальную оценку подтверждает преподавательский checker.

Документация: https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/
и https://github.com/kubernetes-sigs/metrics-server/releases/tag/v0.8.1.
