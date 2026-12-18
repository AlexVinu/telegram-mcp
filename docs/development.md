# Разработка и проверка выпуска

Все команды запускаются из корня проекта на macOS. Для тестов не нужны настоящие аккаунты, токены или сообщения.

## Проверка локального режима

Используйте Python 3.11 или новее. Тест фоновой задачи проверяет plist через системную команду plutil и подменяет запуск через launchctl.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
```

Для проверки панели установите браузер в окружение проекта. Снимок с тестовыми данными появится в `work/panel.png`. Перед заменой иллюстрации в документации просмотрите его вручную.

```sh
mkdir -p work
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.venv/browsers"
.venv/bin/playwright install chromium --only-shell
.venv/bin/python tests/ui_check.py
```

Установите [официальный клиент туннеля](dot.md#установка-клиента), затем выполните `.venv/bin/python tests/check_tunnel.py`. Проверка использует локальный эмулятор OpenAI и тестовый получатель уведомлений. Она не подписывает реальную рабочую область на сообщения.

## Проверка облачного эксперимента

Для модульных тестов нужен Node.js 24 с модулем node:sqlite. Проверка мастера подменяет обращения к Telegram и Cloudflare.

```sh
node --test cloud/tests/cloud.test.mjs
python3 cloud/tests/setup_check.py
```

Для сборки без публикации выполните следующие команды в отдельном терминале. [Инструкция облачного модуля](../cloud/README.md) описывает тест в локальном эмуляторе D1.

```sh
cd cloud
npm ci
npm audit
npx wrangler deploy --dry-run -c wrangler.example.json
```

## Подготовка к публикации

1. Проверьте `git status --short --untracked-files=all` и `git diff --cached`. Убедитесь, что адрес автора коммитов можно раскрывать. Проверьте имена, ссылки, снимки экрана и [правила защиты данных](../SECURITY.md).
2. Установите [Gitleaks](https://github.com/gitleaks/gitleaks/releases). Выполните локальную проверку и сборку архива.

```sh
python3 scripts/check_release.py --gitleaks gitleaks --zip
```

Скрипт проверяет рабочие версии отслеживаемых и новых файлов, видимых Git, включая файлы вне индекса. Он проверяет правила исключения приватных файлов, типы файлов, права запуска и типичные форматы секретов. Gitleaks сканирует временную копию. При успехе архив создаётся в `dist/telegram-mcp.zip`. Он содержит исходники без окружений, служебных файлов Git, скачанного клиента туннеля и локального mcp.json.

3. Проверьте `unzip -l dist/telegram-mcp.zip`. Сверьте состав с планируемым коммитом. Для проекта с историей отдельно выполните `gitleaks git --redact=100 --log-opts="--all" .`. Проверка рабочей копии не охватывает прежние коммиты.
4. Распакуйте архив в пустую папку и повторите тесты. Скрипт не создаёт коммитов и не отправляет проект на GitHub.
