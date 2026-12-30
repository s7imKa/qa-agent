# Тест-кейси energy-spa

Кроки «мок»: підмінені HTTP і WebSocket на qr-dev, `paymentId` у localStorage (`flutter.session_payment_id`, `flutter.session_payment_qr`, `flutter.session_qr_string`).
Кроки «реал»: станція `QA-…` + симулятор (`simulator.md`). Дата без позначки прогону: 2026-12-24_1242; «1347» означає прогін 2026-12-24_1347_manual.

- [TC-001] Meter WS — session_finished — реал, /charging — Stop + Unplug — екран finishing — елемент: qr_session_controller_ws.dart:286 — pass, 2026-12-24 (1347)
- [TC-002] Meter WS — already_finished на зарядці — /charging — повний data — finishing — елемент: charging_screen.dart:49 — fail, 2026-12-24 (1347)
- [TC-003] Meter WS — already_finished при завантаженні — реал, F5 після завершення — — finishing — елемент: charging_screen.dart:49 — fail, 2026-12-24 (1347)
- [TC-004] Status WS — already_finished під час зарядки — мок — повний data — finishing з сумою — елемент: charging_ws_service.dart:246 — skipped, 2026-12-24 (1347)
- [TC-005] Status WS — already_finished при підключенні — мок — повний data — finishing — елемент: charging_ws_service.dart:246 — pass, 2026-12-24 (1347)
- [TC-006] Status WS — без data — мок, summary 409 — немає data — «Очікуємо підтвердження» — елемент: charging_ws_service.dart:248 — pass, 2026-12-24 (1347)
- [TC-007] Status WS — неповні дані — мок, summary 409 — лише energy_wh — «Очікуємо підтвердження» — елемент: charging_ws_service.dart:255 — pass, 2026-12-24 (1347)
- [TC-008] Status WS — суми рядками — мок, summary 409 — "1000", "1500" — «Очікуємо підтвердження» — елемент: charging_ws_service.dart:251 — pass, 2026-12-24 (1347)
- [TC-009] Status WS — без тривалості й повернення — мок — 1000 Wh, 1500 коп. — 15.00 ₴ без цих рядків — елемент: charging_ws_service.dart:259 — pass, 2026-12-24 (1347)
- [TC-010] Status WS — без paymentId — мок, /connect — повний data — лишається connect — елемент: qr_session_controller_ws.dart:249 — pass, 2026-12-24 (1347)
- [TC-011] Summary — перезавантаження — мок, meter мовчить — summary 200 — finishing — елемент: qr_session_controller.dart:384 — fail, 2026-12-24 (1347)
- [TC-012] Meter WS — сокет закрито — мок — summary 200 — finishing — елемент: qr_session_controller_ws.dart:294 — pass, 2026-12-24 (1347)
- [TC-013] Summary — вкладка видима — visibilitychange — 200 — finishing — елемент: qr_session_controller.dart:194 — pass, 2026-12-24 (1347)
- [TC-014] Summary — вкладка видима — visibilitychange — 409 — лишається charging — елемент: qr_session_controller.dart:181 — pass, 2026-12-24 (1347)
- [TC-015] Summary — вкладка видима — visibilitychange — 404 — charging — елемент: qr_session_controller.dart:181 — pass, 2026-12-24 (1347)
- [TC-016] Summary — вкладка видима — visibilitychange — 500 — charging — елемент: qr_session_controller.dart:181 — pass, 2026-12-24 (1347)
- [TC-017] Summary — обрив запиту — route.abort — visibilitychange — charging — елемент: qr_session_controller.dart:181 — pass, 2026-12-24 (1347)
- [TC-018] Summary — дедуплікація — 3 події, затримка 1.5 с — 409 — один запит — елемент: qr_session_controller.dart:168 — pass, 2026-12-24 (1347)
- [TC-019] Meter WS — перепідключення на вкладці — visibilitychange — — новий сокет — елемент: qr_session_controller.dart:194 — pass, 2026-12-24 (1347)
- [TC-020] Summary — без paymentId — /connect, visibilitychange — — немає запиту — елемент: qr_session_controller.dart:167 — pass, 2026-12-24 (1347)
- [TC-021] Мережа — offline/online — setOffline — summary 200 — finishing — елемент: qr_session_controller.dart:156 — pass, 2026-12-24 (1347)
- [TC-022] Meter WS — обрив — close — summary 200 — finishing — елемент: qr_session_controller_ws.dart:294 — pass, 2026-12-24 (1347)
- [TC-023] Meter WS — обрив — close — summary 409 — charging — елемент: qr_session_controller_ws.dart:294 — pass, 2026-12-24 (1347)
- [TC-024] Meter WS — error — подія error — summary 200 — finishing — елемент: qr_session_controller_ws.dart:294 — pass, 2026-12-24 (1347)
- [TC-025] Завершення — чужа зарядка — живий session_finished, charging, кнопка — — station-busy, сесію очищено — елемент: qr_session_controller.dart:998 — skipped, 2026-12-24 (1347)
- [TC-026] Завершення — available — кнопка — — connect, сесію очищено — елемент: qr_session_controller.dart:985 — pass, 2026-12-24 (1347)
- [TC-027] Завершення — preparing — кнопка — — payment, сесію очищено — елемент: qr_session_controller.dart:1016 — pass, 2026-12-24 (1347)
- [TC-028] Завершення — чужий suspended_ev — реал, /finishing — SuspendedEV, кнопка — station-busy — елемент: qr_session_controller.dart:1010 — fail, 2026-12-24 (1347)
- [TC-029] Завершення — відкритий /finishing, чужий charging — реал — Charging, кнопка — station-busy — елемент: qr_session_controller.dart:627 — fail, 2026-12-24 (1347)
- [TC-030] Завершення — закритий екран і вкладка — реал, порт Finishing, кнопка, visibilitychange — — лишається connect — елемент: qr_session_controller.dart:164 — fail, 2026-12-24 (1347)
- [TC-031] Завершення — кабель вставлений — реал, кнопка при finishing — — connect «Від'єднайте кабель» — елемент: qr_session_controller.dart:971 — pass, 2026-12-24 (1347)
- [TC-032] Оплата — мітки uk — 430×900 — 1–90 — не перекриваються — елемент: deposit_card.dart:312 — pass, 2026-12-24 (1347)
- [TC-033] Оплата — мітки uk — 360×780 — 1–90 — не перекриваються — елемент: deposit_card.dart:312 — pass, 2026-12-24 (1347)
- [TC-034] Оплата — мітки uk — 320×700 — 1–90 — не перекриваються й не обрізаються — елемент: deposit_card.dart:312 — fail, 2026-12-24 (1347)
- [TC-035] Оплата — desktop — 1280×900 — 1–90 — мітки в картці — елемент: deposit_card.dart:312 — pass, 2026-12-24 (1347)
- [TC-036] Оплата — мітки en — кнопка мови — 1–90 — «kWh» — елемент: app_en.arb scaleMarkKw — pass, 2026-12-24 (1347)
- [TC-037] nfr — консоль і мережа — реал — — лише favicon.ico 404 — елемент: web — pass, 2026-12-24 (1347)
- [TC-038] Реал — Available і Preparing — статус порту — — connect, payment — елемент: qr_session_controller_ws.dart:183 — pass, 2026-12-24 (1347)
- [TC-039] Реал — Charging — MeterValues 5 с — — лічильники оновлюються — елемент: charging_screen.dart:47 — pass, 2026-12-24 (1347)
- [TC-040] Реал — SuspendedEV і назад — статус вручну — — suspended_ev, потім charging — елемент: qr_session_controller_ws.dart:245 — skipped, 2026-12-24 (1347); pass у 1242
- [TC-041] Реал — Faulted на connect — GroundFailure — — банер «Порт несправний» — елемент: qr_session_controller.dart:877 — pass, 2026-12-24 (1347)
- [TC-042] Реал — зайнята — Charging без платежу, /charging — — «Станція зайнята» — елемент: qr_session_controller.dart:1005 — pass, 2026-12-24 (1347)
- [TC-043] Реал — station_offline — вимкнути auto_reconnect, Reconnect — — екран offline — елемент: qr_session_controller_ws.dart:214 — skipped, 2026-12-24 (1347); blocked у 1242
- [TC-044] Реал — порядок подій — Finishing, Stop + Unplug — — finishing — елемент: qr_session_controller.dart:627 — pass, 2026-12-24 (1347)
- [TC-045] Smoke — connect з вільним портом — реал — Available — «Вставте конектор» — елемент: qr_session_controller.dart:433 — pass, 2026-12-24 (1347)
- [TC-046] Оплата — create_link — реал — 1 кВт·год, порт 1 — тіло {qr_string, connector:1, amount_wh:1000} — елемент: payment_api.dart:140 — pass, 2026-12-24 (1347)
- [TC-047] Оплата — тестова картка і 3DS — реал — «Підтвердити» — RemoteStart і Charging — елемент: payment_api.dart:140 — pass, 2026-12-24 (1347)
- [TC-048] Connect — Unavailable — реал — порт #1 — «Порт на технічному обслуговуванні» — елемент: qr_session_controller.dart:891 — pass, 2026-12-24 (1347)
- [TC-049] Connect — Reserved — реал — порт #1 — «Порт зайнятий» — елемент: qr_session_controller.dart:904 — pass, 2026-12-24 (1347)
- [TC-050] Connect — Faulted, Available, Preparing — реал — GroundFailure — банер і відновлення — елемент: qr_session_controller.dart:877 — pass, 2026-12-24 (1347)
- [TC-051] Оплата — повзунок на мінімум — реал — 1 кВт·год — 1.00 ₴ — елемент: deposit_card.dart:312 — pass, 2026-12-24 (1347)
- [TC-052] Завершення — кнопка при кабелі — реал — Finishing — connect «Від'єднайте конектор» — елемент: qr_session_controller.dart:971 — pass, 2026-12-24 (1347)
- [TC-053] Завершення — підсумок із REST — реал — summary 200 — сума, енергія, тривалість — елемент: finishing_controller.dart:98 — pass, 2026-12-24 (1347)
- [TC-054] Meter WS — формат session_finished — реал — — energy_wh, amount_charged_cents, amount_refunded_cents — елемент: qr_session_controller_ws.dart:286 — pass, 2026-12-24 (1347)
- [TC-055] Зарядка — зміна іншого порту — реал — порт #2 Preparing — екран не змінюється — елемент: qr_session_controller_ws.dart:210 — skipped, 2026-12-24 (1347)
- [TC-056] Зарядка — SuspendedEVSE — реал — статус вручну — екран не ламається — елемент: qr_session_controller_ws.dart:245 — skipped, 2026-12-24 (1347)
- [TC-057] Status WS — реальний already_finished — реал — F5 — подія в status WS — елемент: charging_ws_service.dart:246 — blocked (бекенд шле лише в meter WS), 2026-12-24 (1347)
- [TC-058] Зарядка — Faulted довше 15 с — реал — OverCurrentFailure — екран faulted — елемент: session_config.dart:34 — skipped, 2026-12-24 (1347)
- [TC-059] Завершення — Finishing задовго до StopTransaction — реал — Finishing, через 6 с Stop + Unplug — підсумок з'являється — елемент: finishing_controller.dart:98 — fail (1 раз із 2, нестабільний), 2026-12-24 (1347)
- [TC-060] Завершення — сесія з 0 коп. — реал, перезавантаження /finishing — 0 коп. — підсумок показано — елемент: finishing_controller.dart:89 — fail, 2026-12-24 (1347)

## Прогін 2026-12-24_1515 (b170df39): актуальні результати (замінюють попередні для тих самих ID)
- [TC-001] pass; [TC-002] pass; [TC-003] pass; [TC-011] pass; [TC-026] pass; [TC-027] pass; [TC-028] pass; [TC-029] pass; [TC-030] pass; [TC-031] pass; [TC-032] pass; [TC-033] pass; [TC-034] pass; [TC-035] pass; [TC-036] pass; [TC-037] pass; [TC-039] pass; [TC-042] pass; [TC-046] pass; [TC-047] pass; [TC-053] pass
- [TC-061] Оплата — redirect — реал — `/charging/<qr>?payment_id=` — підготовка, потім зарядка — елемент: qr_session_controller_routing.dart:18 — pass, 2026-12-24
- [TC-062] Завершення — закрити підсумок і F5 — реал, порт Finishing — кнопка, перезавантаження — лишається connect — елемент: qr_session_controller_ws.dart:749 — fail, 2026-12-24
- [TC-063] Завершення — повторний finishing після закриття — мок — status_update finishing — лишається connect — елемент: qr_session_controller_ws.dart:749 — fail, 2026-12-24
- [TC-064] Summary — /connect після завершення — реал, порт Available — відкрити — підсумок — елемент: qr_session_controller_ws.dart:756 — fail, 2026-12-24
- [TC-065] Summary — /<qr> після завершення — реал, порт Available — відкрити — підсумок — елемент: qr_session_controller.dart:447 — fail, 2026-12-24
- [TC-066] Summary — 409 при завантаженні — мок — /charging — лишається charging — елемент: qr_session_controller.dart:181 — pass, 2026-12-24
- [TC-067] Summary — 500 при завантаженні — мок — /suspended — лишається suspended — елемент: qr_session_controller.dart:181 — pass, 2026-12-24
- [TC-068] Завершення — already_finished після закриття — мок — meter подія — лишається connect — елемент: qr_session_controller.dart:638 — pass, 2026-12-24
- [TC-069] Завершення — чужий SuspendedEV після закриття — мок — status_update — банер зайнятості, сесію очищено — елемент: qr_session_controller_ws.dart:672 — pass, 2026-12-24
- [TC-070] Завершення — кнопка при faulted — мок — кнопка — /faulted — елемент: qr_session_controller.dart:1031 — pass, 2026-12-24
- [TC-071] Станція зайнята — порт звільнився — мок — available — /connect — елемент: qr_session_controller_ws.dart:756 — pass, 2026-12-24
- [TC-072] Завершення — подвійний клік — мок — dblclick — один перехід на connect — елемент: qr_session_controller.dart:968 — pass, 2026-12-24
- [TC-073] Завершення — «Назад» браузера — реал — goBack з /finishing — connect, підсумок закрито — елемент: qr_session_controller.dart:607 — pass, 2026-12-24
- [TC-075] Оплата — старий закритий paymentId — мок — новий paymentId, summary 200 — підсумок показано — елемент: qr_session_controller.dart:384 — pass, 2026-12-24
- [TC-076] Завершення — Finishing, знову Charging, кнопка — мок, summary 409 — кнопка — своя зарядка лишається — елемент: qr_session_controller.dart:973 — fail (спостереження), 2026-12-24

## Прогін 2026-12-28_1728 (7996af66): мови інтерфейсу
Крок «мова»: кнопка мови в шапці або `localStorage flutter.app_locale = '"<код>"'` і перезавантаження.
- [TC-036] (застарілий: кнопка тепер відкриває список мов, див. TC-106)
- [TC-077..090] Мови — екран підключення uk,en,de,fr,es,it,pl,pt,nl,bg,ro,et,lv,lt (по кейсу на мову) — реал, 430×900 — вибрати мову — тексти цією мовою — елемент: language_toggle_button.dart:20 — pass, 2026-12-28
- [TC-091..104] Мови — екран оплати тими самими 14 мовами (по кейсу) — реал, порт Preparing — вибрати мову — без обрізань — елемент: connect_payment_screen.dart:546 — pass, 2026-12-28
- [TC-105] Підключення — ціна в картці порту на 360 px — реал, порт #2 Preparing — lv — «39.00 ₴/kWh» повністю — елемент: port_selector_card.dart:436 — fail, 2026-12-28
- [TC-106..109] Список мов — відкриття, клік поза списком, вибір поточної, прокрутка на 320×568 — реал — 14 мов — працює — елемент: language_picker_overlay.dart:27 — pass, 2026-12-28
- [TC-110] Локаль — збереження після F5 — реал — lt — LT — елемент: app_locale_controller.dart:82 — pass, 2026-12-28
- [TC-111..118] Локаль — мова браузера (новий контекст, підмінений navigator.languages) — de-DE, pl-PL, pt-BR, cs+pl, ru+uk, en+uk, без запису в сховище, cs+ja — перша підтримувана або uk — елемент: app_locale_controller.dart:65 — pass, 2026-12-28
- [TC-119..122] Список мов — на зарядці, поверх «немає інтернету», зміна посеред зарядки й на підсумку — реал — дані не губляться — елемент: energy_spa_bootstrap_app.dart:110 — pass, 2026-12-28
- [TC-123..126] Оплата pl — шторка часу, тіло create_link, тестова картка, підготовка — реал — 1 кВт·год — 39 ₴, зарядка — елемент: payment_api.dart:140 — pass, 2026-12-28
- [TC-127..134] Зарядка — pl, de, fr, bg, lt, lv, ro, uk — реал — вибір мови — тексти перекладені — елемент: charging_screen.dart:204 — pass, 2026-12-28
- [TC-135..139] Сесія — пауза (et), помилка (pt), підсумок (nl, bg, lt) — реал, 360×740 — статус у симуляторі — без обрізань — елемент: finishing_screen.dart:78 — pass, 2026-12-28
- [TC-140..142] Стани — немає інтернету (de, pl), офлайн (lt, підмінене WS) — реал/мок — setOffline, station_status_update — переклади — елемент: no_internet_overlay.dart:153 — pass, 2026-12-28
- [TC-143..148] Банери портів (bg, nl, lv, ro) і заголовок (320 px, виносні елементи) — реал — Faulted/Unavailable/Reserved — без обрізань — елемент: connect_title.dart:12 — pass, 2026-12-28
- [TC-149] Переклади — однаковий набір ключів у arb — код — вибірковий перегляд — збігається — елемент: lib/l10n — pass, 2026-12-28
- [TC-150] nfr — консоль на підключенні — реал — — без помилок — елемент: web — pass, 2026-12-28
- [TC-152] Обслуговування — оверлей новою мовою — мок WS — station: maintenance — оверлей — елемент: maintenance_overlay.dart:135 — blocked, 2026-12-28
- [TC-153..160] Синхронізація, сервіс недоступний, «зайнята», вікно помилки, помилки й вікна оплати, некоректний код мови, «Назад» при відкритому списку — мок — переклади й поведінка — елемент: див. звіт 2026-12-28_1728 — skipped, 2026-12-28
- Регресія 2026-12-28: TC-045, TC-046, TC-047, TC-053 — pass.

## Прогін 2026-12-29 (NEQ-30): коми на «Станція офлайн» і «Немає інтернету»
Деталі кроків і результатів: `reports/2026-12-29_1235_NEQ-30/report.md`.
- [TC-161..162] l10n — нові рядки в бандлі — реал — пошук у main.dart.js — нові є, старих немає — елемент: app_uk.arb:194 — pass, 2026-12-29
- [TC-163..166] Офлайн — QR офлайн-станції, текст, F5, повернення на uk — реал — симулятор на інший CP ID — «Сторінка оновиться, як тільки станція повернеться в мережу» — елемент: station_offline_screen.dart:241 — pass, 2026-12-29
- [TC-167..175] Офлайн — бейдж, адреса, заголовки, банери, en, pl, панель — реал і мок — station_status_update — усе видно — елемент: station_offline_screen.dart:150 — pass, 2026-12-29
- [TC-176..177] Офлайн — повернення станції в мережу — реал і мок — повернути станцію — /connect або /charging — елемент: qr_session_controller_ws.dart:450 — pass, 2026-12-29
- [TC-178..189] Немає інтернету — тексти, підключення, оплата, зарядка, офлайн-екран, повторний обрив — реал — setOffline — «…екрана, як тільки…», повернення на той самий екран — елемент: no_internet_overlay.dart:239 — pass, 2026-12-29
- [TC-190] Обслуговування — еталонний рядок — мок — status_update connector_id 1, status maintenance — рядок з комою — елемент: maintenance_overlay.dart:222 — pass, 2026-12-29
- [TC-191..199] Верстка двох екранів — 320, 360, 430, 1280, 1366, 1440 — координати семантики — без виходу за екран — елемент: station_offline_screen.dart:411 — pass, 2026-12-29
- [TC-200] nfr — консоль і мережа — реал — два екрани — без винятків JS — елемент: network_status_service.dart:60 — pass, 2026-12-29

## Прогін 2026-12-29_1244 (NEQ-32): ціна в картці порту
Очікування скрізь: ціна з одиницею видна повністю. Деталі: `reports/2026-12-29_1244_NEQ-32/report.md`.
- [TC-105] 360 px, «Підготовка» (перевірено uk, не lv) — pass, 2026-12-29 (див. TC-214)
- [TC-201..207] Ширини — реал — 320, 360, 375, 390, 430, 280, 320×568 — ціна повна — елемент: port_selector_card.dart:439 — pass, 2026-12-29
- [TC-208..212] Значення ціни — мок charging/status — 1.00…99999.99; перенос на 345 px — елемент: port_selector_card.dart:463 — pass, 2026-12-29
- [TC-213..216] Оплата — реал, порт Preparing — uk 320/360, en, pl — елемент: port_selector_card.dart:555 — pass, 2026-12-29
- [TC-217..218] JS-збірка — новий контекст з iPhone userAgent і navigator.vendor — 320×568 — елемент: web/index.html:146 — pass, 2026-12-29
- [TC-219..225] Значки статусів — симулятор (без тарифу: мок) — 320 px — елемент: port_selector_card.dart:32 — pass, 2026-12-29
- [TC-226..231] Мови uk, en, pl, nl, de, es — 320 px — елемент: l10n pricePerKwhLabel — pass, 2026-12-29
- [TC-232..235] Великий шрифт — CDP Page.setFontSizes 21/24/32 — 320, 360 px — елемент: port_selector_card.dart:479 — pass (на 200 % ціна дрібна), 2026-12-29
- [TC-236..240] 430 px в один рядок, вибір порту, зміна ширини, порожні ціна й потужність — елемент: port_selector_card.dart:439 — pass, 2026-12-29
- [TC-241] nfr — консоль і HTTP на підключенні — без помилок — pass, 2026-12-29
- [TC-242] Прод 320 px — blocked; [TC-248] справжній Safari — blocked, 2026-12-29
- [TC-243..247, TC-249, TC-250] опис 32 символи, «Перевірка», прокрутка, лоадер, живий тариф, 800–1440 px, решта 8 мов — skipped, 2026-12-29

## Прогін 2026-12-29_1251 (NEQ-31): одиниці «кВт» і «кВт·год»
Кроки, дані й очікування: `reports/2026-12-29_1251_NEQ-31/report.md`.
- [TC-251..256] Одиниці uk — картки портів і «Час зарядки» — реал, порти 22/150/7 — «кВт», «₴/кВт·год», «кВт МАКС» — елемент: energy_slider_card.dart:196 — pass, 2026-12-29
- [TC-257] Одиниці uk — порт без потужності — «— кВт МАКС» — елемент: energy_slider_card.dart:191 — skipped, 2026-12-29
- [TC-258..261] Оплата uk — повзунок, мітки, 320 і 1280 px — «кВт·год» — елемент: deposit_card.dart:313 — pass, 2026-12-29
- [TC-262..264] Зарядка uk — число, підказка графіка, ЕНЕРГІЯ — «кВт», «кВт·год» — елемент: power_card.dart:102 — pass, 2026-12-29
- [TC-265..268] Пауза й підсумок uk — статус SuspendedEV, утримати «Зупинити», 360 px — «кВт», «кВт·год» — елемент: finishing_screen.dart:501 — pass, 2026-12-29
- [TC-269..276] Одиниці en — ті самі екрани, перемикання мови — «kW», «kWh» — елемент: app_en.arb:146 — pass, 2026-12-29
- [TC-277..278] Одиниці pl, de — оплата — «kW», «kWh» — елемент: app_pl.arb:146 — pass, 2026-12-29
- [TC-279..281] create_link, підсумок проти REST, консоль і HTTP — реал — без розбіжностей — елемент: payment_api.dart:35 — pass, 2026-12-29
- [TC-282] Зарядка uk — 320 і 1280 px — без обрізання — елемент: stats_row.dart:37 — skipped, 2026-12-29

## Прогін 2026-12-29_1301 (NEQ-34): «Енергія» і «Витрачено» після повторного QR
Кроки, дані й очікування: `reports/2026-12-29_1301_NEQ-34/report.md` (скрипти `*.js` поруч).
- [TC-283..285] Повторний QR, пояс Київ — значення сесії й ростуть — реал — charging_controller.dart:347 — pass, 2026-12-29
- [TC-286..288] Повторний QR, пояс Europe/Warsaw — значення ростуть — реал, wasm і JS — meter_data.dart:30 — fail, 2026-12-29
- [TC-289..290, TC-293..296, TC-312] Злиття кадрів — підмінений meter WS — charging_controller.dart:347 — pass, 2026-12-29
- [TC-291, TC-315] Кадр-повтор сервера = енергія сесії — реал — payment_meter_ws_service.dart:219 — pass, 2026-12-29
- [TC-292, TC-302..303] Зупинка кнопкою й підсумок проти REST — реал — finishing_screen.dart:501 — pass, 2026-12-29
- [TC-297..301, TC-305..306, TC-310..311] Бюджет, великі значення, пауза, маршрути — реал і мок — pass, 2026-12-29
- [TC-304, TC-307..309] Smoke і nfr — реал — pass, 2026-12-29
- [TC-313] Графік після 90 с відкинутих кадрів — skipped, 2026-12-29
- [TC-314] Обрив meter WS посеред сесії — blocked, 2026-12-29

## Прогін 2026-12-29_1315 (NEQ-45): порт зламався під час оплати
Кроки, дані й очікування: `reports/2026-12-29_1315_NEQ-45/report.md`.
- [TC-316..318] Причина і гроші у вікні — реал, порт Faulted під час 3DS — повернення з банку — «порт несправний», сума — елемент: charging_not_started_dialog.dart:25 — fail, 2026-12-29
- [TC-319..321] Без поради повторити, без «Банк не підтвердив», тіло create_link — реал — pass, 2026-12-29
- [TC-322] Причина у статусі платежу (NEQ-44) — реал — елемент: payment_api.dart:56 — blocked, 2026-12-29
- [TC-323..328] Маршрути з payment_id і failed — реал — вікно на /connect чи /payment — елемент: qr_session_controller.dart:392 — pass, 2026-12-29
- [TC-329..333] Вікно: кнопка, F5, Esc, клік поза, подвійний клік — реал — pass, 2026-12-29
- [TC-334..337, TC-339..342] Статуси expired, 404, 500, created, paid — мок — елемент: qr_session_controller.dart:532 — pass, 2026-12-29
- [TC-338] Обрив мережі на статусі — мок — skipped, 2026-12-29
- [TC-343..348, TC-350] Справний порт, en, es 320, 1280, 430, ключі 14 мов, консоль — pass, 2026-12-29
- [TC-349] Вигляд 11 мов — skipped; [TC-351] прод — blocked, 2026-12-29

## Прогін 2026-12-29_1326 (NEQ-38), екран «Сесію завершено», великий шрифт
- [TC-352..354] NEQ-38 — дата з роком і повернення повні — 360 px, 26 px, реальна сесія та «00:36, 02.12», «+317.26 ₴» — значення під назвою — елемент: finishing_screen.dart:777 — pass, 2026-12-29
- [TC-355..357] NEQ-38 — 320 px 26/32 px, 360 px 48 px, граничні суми — не обрізаються — елемент: finishing_screen.dart:777 — pass, 2026-12-29
- [TC-358..369] Реальний підсумок, рядки, сховані рядки, блок кабелю, 14 мов — елемент: finishing_screen.dart:405 — pass, 2026-12-29
- [TC-370] Кнопка «Почати нову сесію» uk 26 px — повний напис — елемент: finishing_screen.dart:989 — pass, 2026-12-29
- [TC-371] Кнопка: bg/fr/ro 26 px, uk 32 px, 360/320 px — повний напис — елемент: finishing_screen.dart:989 — fail, 2026-12-29
- [TC-372..385] Клік і подвійний клік, 409/404/завантаження, F5, 430/1280, JS-збірка, консоль — елемент: finishing_screen.dart:938 — pass, 2026-12-29
- [TC-386..387] Напис кнопки в інших 10 мовах, рядки після REST (bg/fr/ro) — pass, 2026-12-29
- [TC-388..391] Shimmer, плашка нової сесії, прод, реальний телефон — skipped, 2026-12-29
