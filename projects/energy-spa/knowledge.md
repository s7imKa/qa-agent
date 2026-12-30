# energy-spa: карта проєкту

## Відомі особливості (НЕ баг)

## Факти про тестування (2026-12-24)
- Підготовка станції та симулятор: `simulator.md`.
- 2026-12-24 cabinet-dev відповідав `403 Forbidden`, qr-dev працював.
- Екрани сесії можна перевіряти без оплати: `page.route('**/api/v1/**')` + `page.routeWebSocket` і ключі localStorage `flutter.session_qr_string`, `flutter.session_payment_id`, `flutter.session_payment_qr` (значення в JSON-лапках). Приклад: `reports/2026-12-24_1145_b12a47ad/scenarios.js`.
- Текст екрана Flutter: клікнути `flt-semantics-placeholder`, далі читати вузли `flt-semantics`.
- Повернення на вкладку імітується `document.dispatchEvent(new Event('visibilitychange'))`.
- Один `browser_run_code_unsafe` довший приблизно за хвилину може закрити браузер: ділити на порції по 3–5 сценаріїв. Об'єкти на `page` між викликами не зберігаються.

## Факти з прогону 2026-12-24_1242 (реальна станція)
- Нова станція в кабінеті має пароль OCPP (`auth_password` у відповіді `.../charging-stations/_/create`). Без нього в симуляторі бекенд не відповідає на BootNotification і порти не з'являються.
- Порти нової станції: увімкнути «Відображення», задати тариф і потужність, «Зберегти зміни».
- Симулятор має HTTP API: `GET /api/state`, `PATCH /api/connectors/{n}`, `POST /api/connectors/{n}/unplug`, `PATCH /api/config`, `GET /api/log?limit=N`.
- Monobank test: «Оплатити карткою», картка, «Оплатити 1 ₴», далі fake-3DS «Підтвердити» (таймер ~60 с). `create_link` повертає `public_payment_id`.
- Порядок реального бекенду при завершенні: status `Finishing`, meter `session_finished`, status `Available`. На повторному відкритті meter WS шле `session_already_finished` і закривається з 1000.
- Playwright MCP тут закриває браузер приблизно через 30–60 с: перед довгим сценарієм `browser_close`, один сценарій на виклик.

## Факти з прогону 2026-12-24_1347
- Після закриття браузера localStorage зникає. `public_payment_id` треба взяти з відповіді `create_link` (перехопити `page.route`), потім відновлювати сесію трьома ключами `flutter.session_*`.
- Поля порту в кабінеті (потужність, тариф, опис) заблоковані, доки «Відображення» не стане «Активний».
- Симулятором зручно керувати через `page.request` на `http://localhost:9002/api/connectors/{n}` прямо зі скрипта SPA.
- `connector_info` на свіжому з'єднанні не показує Finishing (віддає Available). Finishing приходить лише як `status_update` при зміні, тому статус змінюй після відкриття сторінки.
- Статус платежу: `/api/v1/payment/status/simple/<id>`. Для сесії з нарахуванням 0 коп. віддає `failed`.

## Факти з прогону 2026-12-24_1515
- `connector_info` на свіжому з'єднанні віддає Finishing, якщо порт у Finishing (спостереження з 1347 про Available не підтвердилось).
- monobank test після 3DS лишається на «Оплачено успішно» без редиректу. SPA відкривати вручну: `/charging/<qr>?payment_id=<public_payment_id>`.
- Відповідь `create_link` читати через `page.route` + `route.fetch`, бо після переходу на monobank тіло недоступне.
- Вхід у кабінет губиться між викликами браузера: кожен скрипт логіниться сам.
- Меню картки станції (видалення): кнопка в предку заголовка з назвою, пункт «Видалити», потім «Видалити станцію».

## Факти з прогону 2026-12-28_1728
- Мови: 14 (`kSupportedLocales`), вибір зберігається в `localStorage flutter.app_locale` (значення в JSON-лапках). Кнопка мови відкриває список.
- Шар семантики Flutter перехоплює `locator.click`: клікати `page.mouse.click` по центру `boundingBox()`.
- Для відновлення сесії потрібні також `flutter.session_connector_id` і `flutter.session_connector_qr`; без них `/charging` веде на `/connect`.
- Мову браузера можна імітувати: `browser.newContext({locale})` + `addInitScript` для `navigator.languages`.
- Ручний «Reconnect» симулятора одразу підключається знову; `station_offline` відтворюється через `routeWebSocket` і `{event:'station_status_update',data:{is_online:false}}`.

## Факти з прогону 2026-12-29 (NEQ-30)
- Реальний station_offline: через `PATCH /api/config` перемкнути симулятор на інший CP ID (`auto_reconnect:false`), потім «Reconnect». Бекенд бачить офлайн із затримкою (десятки секунд). Повернути CP ID станції і «Reconnect».
- Обслуговування моком: `status_update` з `{connector_id:1,status:'maintenance'}`. Пуш `{station:'maintenance'}` без connector_id на багатопортовій станції ігнорується.
- Браузер Playwright може закриватися між викликами: перед скриптом робити `browser_close`, у скрипті заново логінитись у кабінет.
- У списку тарифів кабінету є два схожі: брати `Test tariff` з `exact: true`.

## Факти з прогону 2026-12-29 (NEQ-32)
- Збільшений шрифт імітується CDP: `page.context().newCDPSession(page)`, `Page.enable`, `Page.setFontSizes {standard:32}`.
- JS-збірку (як на iPhone) дає новий контекст з iPhone userAgent і `navigator.vendor = 'Apple Computer, Inc.'`.
- Ціни, потужність і тариф у списку портів підміняються через `page.route('**/api/v1/charging/status')`; опис порту так не змінюється.
- Скріншот раніше ніж за ~1 с після появи екрана може бути без частини тексту (шрифт ще вантажиться).
- Перед видаленням станції зняти всі ширини: після видалення SPA з нею не перевірити.

## Факти з прогону 2026-12-29 (NEQ-31)
- Одиниці: uk «кВт», «кВт·год»; en, pl, de «kW», «kWh» (переклади `lib/l10n/app_*.arb`).
- Браузер Playwright закривається посеред довгого скрипта: перед сценарієм `browser_close`, скрипт короткий; сесію зарядки відновлювати через `addInitScript` з ключами `flutter.session_*` (connector_id числом).
- monobank test: кнопка «Оплатити карткою», поля `input[autocomplete=cc-number|cc-exp|cc-csc]`, «Оплатити» клік по координатах (215,783 на 430×900), далі «Підтвердити» у фреймі.
- Незавершений платіж тримає порт: повторний `create_link` дає 409 «Charging session already active», тоді брати інший порт.
- Поле потужності порту в кабінеті цілочисельне (7.4 стає 7).

## Факти з прогону 2026-12-29_1301 (NEQ-34)
- Браузер Playwright закривається, якщо `browser_run_code_unsafe` довший приблизно за 20 с: сценарії тримати коротшими.
- Симулятор: `energy_wh` рахується від нуля в межах транзакції, `meterStart` дорівнює значенню до старту. Для чистої сесії перед стартом `PATCH energy_wh: 0`. Зміна `energy_wh` посеред транзакції псує `meterStop` і підсумок (це не баг SPA).
- Потужність симулятора задається `POST /api/connectors/{n}/power {target_power_w}`.
- Meter WS: кадр-повтор після підключення має `timestamp` без зони, живі кадри з `+02:00`. Перевіряти екрани сесії також із `timezoneId: 'Europe/Warsaw'`.
- Утримання «Утримуйте, щоб зупинити» спрацьовує мишею (215,856 на 430×900, 1.5 с) лише до ввімкнення семантики Flutter.

## Факти з прогону 2026-12-29_1315 (NEQ-45)
- Тестовий monobank після 3DS має кнопку «Повернутись на сайт»: повернення на `/charging/<uuid>/?payment_id=…&connector_id=N`. Кнопка є лише одразу після оплати, після перезавантаження її немає.
- Порт у Faulted під час 3DS: банк «Сплачено», `payment/status/simple` одразу `{"status":"failed"}` без причини.
- Вікно «Зарядка не почалась»: у semantics видно лише кнопку «Зрозуміло», текст перевіряти скріншотом.
- Увесь шлях SPA, monobank, 3DS, повернення вміщується в один `browser_run_code_unsafe` (~13 с); між викликами браузер може закритись.

## Факти з прогону 2026-12-29_1326 (NEQ-38)
- Мок `payment/summary` на `/finishing` працює лише зі справжнім `payment_id` (з вигаданим SPA summary не запитує) і в контексті з `serviceWorkers:'block'`. Для 409/404 ще блокувати meter WS (`routeWebSocket`), інакше підсумок приходить із `session_already_finished`.
- `GET /api/v1/payment/summary/<id>` і `/finishing` працюють і після видалення станції.
- `amount_wh:90000` у create_link дає повернення понад 3500 ₴ (тариф `Test tariff` близько 39 ₴/кВт·год).
- Кілька скріншотів зручно зводити в один кадр через `setContent` з base64. Скріншот одразу після відповіді summary може бути ще без рядків REST: чекати ≥1.8 с.
