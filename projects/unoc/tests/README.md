# Регресійні автотести (створено QA-агентом)

Тести на Playwright (TypeScript). Кожен створений з тест-кейсу, який агент пройшов вручну, і перевірений на зелений
перед збереженням.

    npm install
    BASE_URL=https://dev.example.com QA_USER=... QA_PASS=... npx playwright test

`specs/` — тести, `support/` — спільні допоміжні файли (вхід тощо), `manifest.json` — походження кожного тесту.
