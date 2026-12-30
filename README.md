# QA-агент

Тестує сайти в браузері, складає звіт і надсилає його в Telegram. Також сам перевіряє dev після пайплайнів GitLab.

## Що потрібно

- macOS, Python 3.9+
- [Claude Code](https://claude.com/claude-code): команда `claude`, виконаний вхід
- Node.js (команда `npx`)
- Google Chrome

Усі команди виконуйте з кореня папки `qa-agent`.

## 1. Встановіть залежності

Потрібні лише для іконки в меню macOS:

```bash
python3 -m venv .venv
.venv/bin/pip install rumps
```

## 2. Створіть `config.json`

У корені папки:

```json
{
  "gitlab_url": "https://gitlab.example.com",
  "gitlab_token": "<токен GitLab>",
  "branch": "dev",
  "poll_interval_sec": 90,
  "telegram_bot_token": "<токен бота від @BotFather>",
  "telegram_chat_id": "<id вашого чату>",
  "browser": "chrome"
}
```

Без Telegram залиште обидва поля `telegram_*` порожніми.

## 3. Додайте проєкт

Створіть файл `projects/<назва>/config.json`:

```json
{
  "url": "https://dev.example.com",
  "gitlab_path": "group/project",
  "login": { "username": "<логін>", "password": "<пароль>" },
  "smoke_pages": ["/"],
  "focus": "що перевіряти насамперед",
  "enabled": true
}
```

Якщо вхід на сайт не потрібен, вкажіть `"login": null`.

`config.json` містить секрети. Ці файли вже є в `.gitignore`, не комітьте їх.

## 4. Запустіть першу перевірку

```bash
./bin/qa test <назва> "що перевірити"
```

Або будь-який сайт без налаштування проєкту:

```bash
./bin/qa url https://example.com "що перевірити"
```

У Claude Code те саме робить команда `/qa <назва або URL> [що перевірити]`.

Перевірка триває 10–30 хвилин. Звіт: `projects/<назва>/reports/<дата>_<коміт>/report.html`.

## 5. Увімкніть автоперевірки

Оберіть один спосіб:

```bash
./bin/qa menubar    # у фоні, з іконкою в меню macOS
./bin/qa start      # у терміналі
```

Агент стежить за пайплайнами проєктів з `"enabled": true`. Керувати ним можна в Telegram командою `/menu`.

Зупинити: `./bin/qa menubar stop` або `Ctrl+C` у терміналі.

## Корисне

| Що | Де або як |
|----|-----------|
| Карта проєкту (що знає агент) | `projects/<назва>/knowledge.md` |
| Лог іконки та watcher | папка `logs/` |
| Показати старі дані | `.venv/bin/python tools/cleanup.py [проєкт]` |
| Видалити старі дані | те саме з `--apply` |
