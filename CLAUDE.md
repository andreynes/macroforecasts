# macro_forecast_site — краткая карта для ИИ

Flask-сайт макропрогнозов (`app.py`, шаблоны `templates/`, данные — Excel/JSON в корне и `data/`), деплой —
Docker-образ в Yandex Serverless Containers через `deploy_yc.sh`.
URL: https://bba2agi0c621jbhicgod.containers.yandexcloud.net/ . Общий запуск/формат данных — `README_RU.md`;
ручной гайд для пользователя — `ИНСТРУКЦИЯ.md` (обновлять вместе с этим файлом).

## Страницы инфляции (`/inflation/weekly`, `/inflation/monthly`) — с 15.11.2026 данные в JSON
- Данные: `data/inflation_weekly.json` (20 блоков: ITOGO, MODEL_COMPARISON, … CATEGORY_WEEKLY) и
  `data/inflation_monthly.json` (15 блоков: LATEST, TABLE1, … DIFFUSION) + поле `data_as_of`; отдаются
  `/api/inflation/weekly|monthly` (под входом, не в PUBLIC_PATHS), на сайт — `publish.sh inflation_weekly|inflation_monthly`.
- Шаблоны: блоки — `let NAME;`, основной код `(function(){…})()` обёрнут в `initInflationPage()` и запускается после
  загрузки JSON; сбой (401/сеть) — `window.showDataLoadError()` из base.html (сообщение + «Войти заново»). Служебные
  константы кода (MONTHS_SHORT, RANGES, W/M в функциях, METRICS…) остаются в шаблонах.
- Скрипты — проект `~/Desktop/Совкомбанк/Инфляция` (см. его `CLAUDE.md`), общий модуль `site_data.py` (SITE_DIR):
  неделя — `tools/sync_site_data.py` (блоки верхнего уровня из `inflation_dashboard.html` → JSON), месяц —
  `update_table1_and_charts.py`, `update_demand_supply_cbr.py`, `update_fx_sensitivity*.py` (пишут блоки в JSON).
  По средам `run_add_week.sh` сам публикует неделю, если `add_week.py` без «🚩 АНОМАЛИЯ» (иначе — причина в add_week.log).
- Недельный шаблон сайта по разметке/JS — копия `dashboard_template.html` (кроме загрузки данных): правки делать в обоих.
  Месячный шаблон сайта содержит разделы, которых нет в локальном `dashboard_template_monthly.html` — не перегенерировать целиком.
- С 03.12.2026 в недельном JSON блок `MONTH_PRELIM` (build_dashboard.build_month_prelim): оценка месяцев, которых ещё нет у ЦБ,
  по строкам TABLE1 (калибровка v5; секции целиком — взвешенная сумма частей; SAAR по числу дней недель месяца). Отдаёт
  `/api/inflation/prelim` (под входом, кеш по mtime); месячная страница вставляет столбец «ноя 26*» перед «ср. 3 мес.».
  С 07.12.2026 «% м/м» оценки — БЕЗ сезонности, с 1-го числа до конца месяца (ИПЦ — «с начала месяца» Росстата из
  weekly_mtd.json, остальное — недельные NSA-агрегаты v5, стык месяцев — долей по дням), как в других столбцах; прежнее SA — mm_sa.
- График «устойчивые компоненты» месячной страницы оценку из неделек НЕ включает (23.12.2026 добавили и по просьбе
  пользователя убрали) — только данные ЦБ и своя оценка по месячному релизу Росстата.
- Коридор устойчивых компонентов `/inflation/weekly` — с 01.2024, на той же оси — ключевая ставка (`/api/key_rate`, под входом:
  решения ЦБ до 2025 — `_KEY_RATE_HISTORY` в app.py, с 2026 — yf.build_key_rate_series по сегодня; новые решения берутся из книги доходностей).
- С 24.12.2026 после коридора `/inflation/weekly` — «Вклад компонентов в устойчивую инфляцию» (блок `CORE_DECOMP_4W`,
  build_dashboard.build_core_decomp): «без плодоовощей, нефтепродуктов и ЖКУ» 4-нед. SAAR = Σ доля группы ЦБ × её 4-нед. SAAR,
  8 блоков (CORE_DECOMP_BUCKETS), расхождение с калиброванным рядом разнесено по весам; новые блоки в JSON сайта — `NEW_BLOCKS` в sync_site_data.py.
- Платформа сама сжимает ответы gzip (/api/inflation/weekly: 948 КБ → 200 КБ) — сжатие в app.py не нужно.

## Этап 5 (неделю публикует ВМ) — ветка feature/stage5, НЕ слита (готовится к 26.11.2026)
- `/api/inflation/commentary` (под входом) — `data/inflation_commentary.json` (commentary.py), в DATA_JSON_FILES (/diag/data);
  раздел publish `inflation_weekly` — файл необязательный (`optional`: нет файла — раздел публикуется без него).
- Блок «Коротко о неделе» над первым графиком `/inflation/weekly` — только если `latest.week` = последняя неделя ITOGO.
- Переключение — `ops/stage5.sh --check|--on|--off [--dry-run]` в репозитории инфляции; разбор включается на ВМ (COMMENTARY=1),
  только когда код сайта с этой веткой выложен (иначе publish ждал бы файл в /diag/data и падал).

## Выкладка
С 14.11.2026 все накопленные правки (рубль, НГД, Метрика, data_scripts, data/*.json) закоммичены в `main` —
рабочая папка и коммит совпадают. Точка отката до этого коммита — ветка `before-2026-11-14`.
- Код сайта: `./release_all.sh "сообщение"` (коммит, push, `deploy_yc.sh`, проверка вкладок) — по просьбе пользователя.
  Данные — не выкладкой, а `./publish.sh` (см. ниже).
- Только код страниц инфляции: `~/Desktop/Совкомбанк/Инфляция/deploy_inflation_site.sh` (данные — publish.sh).
- Пароль: вкладка «Макропрогнозы» (`/` и её API, см. `PUBLIC_PATHS` в `app.py`) открыта всем, остальное — после входа через форму `/login`
  (`site_auth.py`, cookie на 30 дней; Basic Auth в Yandex Serverless Containers не работает — платформа забирает заголовок Authorization).
  Логин/пароль — в `~/.config/macro/site_auth.env` (вне репозитория, не читать и не печатать); `deploy_yc.sh` без этого
  файла останавливается, `--no-auth` выкладывает без пароля.
- План дальнейших работ (вынос данных в Object Storage, автовыкладка из GitHub) — документ «План: порядок в проекте
  и вынос данных из сайта» в Claude.

## Данные в Object Storage (шаг 2 «данные отдельно от сайта»: этапы A–C — 14–15.11.2026)
- Приватный бакет `macro-site-data` (версионирование), смонтирован в контейнер только на чтение:
  `--mount type=object-storage,mount-point=/mnt/site-data,bucket=macro-site-data,mode=ro` в `deploy_yc.sh`.
  Сервисные аккаунты: `macro-sa` (сайт) — `storage.viewer`, `macro-publisher` (запись) — `storage.uploader`, обе роли
  на каталог (yc 0.159 не умеет роли на бакет; в каталоге один бакет — при появлении второго сузить обе роли).
- В бакете: `data/*.json` (11 файлов: ruble_fx, ruble_page, cbr_fx_ops, cny_volumes, exporters_need, futoi_households,
  oil_exports, ngd_dashboard, cbr_models, inflation_weekly, inflation_monthly), `excel/*.xlsx` (5 книг), `data/manifest.json`.
- Дата данных в manifest — явное поле `data_as_of` в JSON (пишут ngd_model.py, oil_exports.py, скрипты инфляции,
  с 22.11.2026 update_futoi.py и update_cny_volumes.py); нет поля — последняя дата в файле не позже сегодняшней
  (22.11.2026 так взялась дата из служебного поля `updated` — «данные по 22.11» у юаня без торгов).
  ПЛАН (после этапа 5): publish.py не берёт дату из служебных полей (updated, generated и т.п.).
- moex: update_futoi.py пишет только завершённые торговые дни (сегодня — после закрытия: будни 23:50, выходные 19:00 МСК
  + 15 мин); оба скрипта переписывают файл, только если изменились данные (иначе байт в байт прежний → «загружать нечего»).
- `app.py`: JSON — `_data_file(name)` (DATA_DIR=/mnt/site-data/data, иначе `data/` из образа); книги — переменные
  `DATA_FILE`, `ANALYST_FORECASTS_FILE`, `YIELD_FILE`, `IRS_FILE`, `CC_FILE`, нет файла — копия из образа с тем же именем
  (`_main_book()`, `af._analyst_file()`, `yf._cached_read_excel()`). Кеш книг по mtime на монтировании работает.
- Изменение в бакете доходит до сайта за 1–4 мин; пока расходится, экземпляры контейнера отвечают по-разному.
- Раздел `moex` (futoi_households.json, cny_volumes.json) с 17.11.2026 публикует ОБЛАЧНАЯ МАШИНА (таймер moex,
  юань — пн–пт 19:30; фьючерсы — сразу после закрытия дня: 00:20 ежедневно, сб–вс 19:20, запасной 08:10 ежедневно (с 08.12.2026), inflation/tools/run_moex_vm.sh); раздел `ruble` их не содержит, update_ruble_tab.sh считает их
  на Mac только локально. Откат раздела трогает только файлы, которые сейчас в нём.
- С 20.11.2026 данных НЕТ ни в git, ни в образе (`.gitignore`, `.dockerignore`): `data/*.json` и 5 книг (macro_main_linked,
  analyst_forecasts, yield_forecast_data, «Денежный рынок – Ставки_исправлено_v2», «Условия кредитования ЦБ») — только бакет.
  На Mac/машине файлы лежат на диске (их пишут расчёты, читает publish.sh). Резервной копии из образа больше нет: нет
  файла в бакете — у вкладки ошибка. Неиспользуемые Excel в корне (PBC…, «Данные по физикам», Минфин…) оставлены.
- ВЫКЛАДКА ОБРАЗА ДАННЫЕ НЕ ОБНОВЛЯЕТ. Данные на сайт — только `./publish.sh <раздел>` (ruble, moex, ngd, cbr_models, macro,
  analysts, yield, inflation_weekly, inflation_monthly, credit, gdp, consumer), откат — `./publish.sh --rollback <раздел>`. Логика — `data_scripts/publish.py`: проверка (JSON без
  NaN/Infinity, Excel с нужными листами; хоть один плох — ничего не грузится) → загрузка изменённых (SHA-256 против
  манифеста) под ключом macro-publisher → manifest.json (по файлу: published_at, as_of, sha256, version_id; по разделу —
  история 10 публикаций, первая — `baseline` того, что уже лежало) → вход /login и ожидание sha в `/diag/data`
  (3 совпадения подряд, до PUBLISH_WAIT=420 с) → страницы раздела 200. Откат берёт версию из истории (yc 0.159 не умеет
  list-object-versions — поэтому version_id хранятся в манифесте).
- Пути publish.sh — из окружения: SITE_DIR, SITE_URL, DATA_BUCKET, PUBLISHER_KEY (`~/.config/macro/publisher-key.json`),
  YC_PUBLISHER_HOME (`~/.config/macro/yc-publisher` — отдельный HOME для yc, настройки пользователя не трогаются),
  SITE_USER/SITE_PASS или SITE_AUTH_FILE, PY, YC. Ключ не печатать.
- На облачной машине: `PUBLISH_AUTH=instance` (доступ от сервисного аккаунта машины, без PUBLISHER_KEY),
  `SITE_AUTH_LOCKBOX_ID=e6q09c2gll0osrvbi873` (пароль сайта из Lockbox); `--dry-run` — всё, кроме загрузки и manifest.
- `/diag/data` (под входом): для каждого файла — источник (бакет/образ), размер, mtime, sha256.
- `/status` (под входом, `site_status.py`, кеш 5 мин, в меню не выведена): светофор по разделам из manifest.json (расписания и пороги — `SCHEDULES`),
  кто опубликовал — поле `published_by` (пишет publish.py: `PUBLISHER_NAME`, иначе macro-calc при PUBLISH_AUTH=instance, иначе Mac),
  блок машины — папки parallel/macro-calc/ и backup/ смонтированного бакета (итог сверки — `compare.json` в папке расчёта, если есть).
- «Обновлено» на главной — `published_at` книги macro_main_linked.xlsx из манифеста (МСК), нет манифеста — пусто.
- `/export` (открыт всем) — новая книга только с листом `main` (значения, без других листов/связей/путей), имя прежнее,
  кеш по (путь, mtime) — `_export_main_only()`.
- Этап D (инфляция) — 15.11.2026. Дальше — этап E (GitHub Actions + Lockbox) — только после подтверждения.

## Облачная машина считает и публикует сама (с 02.12.2026, просьба пользователя: «максимально автономно в облаке»)
- Бакет — источник правды: перед расчётом машина берёт текущие файлы раздела (`publish.sh <раздел> --pull [--extra ключ=путь]`;
  заменённый файл — рядом `.before-pull`), публикует, только если результат изменился.
- `ops/vm/site_jobs.sh analysts|cbr_models|yield` + юниты `ops/vm/systemd/site-job@.service`, таймеры: analysts — 9:10–21:10
  каждые 3 ч (Google-таблица, сравнение по содержимому листов); cbr_models — каждый час 8:25–22:25, расчёт раз в день и после новой
  книги «Макропрогнозов» в бакете (метка `~/.local/state/site_jobs/cbr_models.done`; data/raw модели после расчёта — к версии git);
  yield — 9:40 (update_kbd.py, update_frmax.py дописывают книгу из бакета).
- Месячная инфляция — `inflation-month.timer` (12:00, 19:05, 21:00; репозиторий инфляции, `tools/run_monthly_vm.sh`); launchd Mac
  выключен (plist — `~/.config/macro/launchd_moved_to_vm/`).
- С 02.12.2026 «Рубль» и «НГД» тоже на машине: `site_jobs.sh ngd|ruble`, таймеры каждый час (8:35/8:45–22:35/22:45), расчёт —
  при новых входных книгах или раз в половину дня (до/после 16:00), общая блокировка. Входные книги — `data_scripts/inputs_sync.py`:
  Mac `push` (launchd `com.andrejkrylov.inputs-push` = `ops/mac/push_inputs.sh`, каждые 15 мин; список — INPUTS/DIRS: RMM, ОРФР,
  «Данные по рублю», считалка, данные модели экспортеров, raw/bonds и .fnb_cache архивами, книги НГД) → `s3://…/inputs/`;
  машина `pull` в ~/rub, ~/ngd. Код НГД и модели экспортеров — git, remote `macro-calc:git/ngd.git`, `macro-calc:git/exporters.git`
  (GitHub-репозиториев нет: создание через API не разрешено); на машине клоны ~/ngd, ~/rub/Модель экспортеров — `git pull`.
  minfin.gov.ru машине отвечает 503 → ФНБ: Mac `fnb_minfin.py --check` в push_inputs.sh (2–8 раб. день, раз в 6 ч), машина
  `FNB_OFFLINE=1`. Пути: SITE_DIR, NGD_DIR, RUB_DIR, EXPORTERS_DIR (по умолчанию — Mac). Сверка 02.12: 7 JSON — бит в бит.
- `publish.py`: VM_SECTIONS (ngd, ruble, analysts, cbr_models, inflation_monthly, gdp, credit, consumer) с Mac не публикуются
  (только `PUBLISH_FROM_MAC=1`). `update_ruble_tab.sh --publish` на Mac: push книг + запуск site-job@ruble на машине.
- С 02.12.2026 и ОРФР/модель экспортеров на машине: `site_jobs.sh exporters` (будни 10:20) — `update_orfr.py --auto` (страница ЦБ
  analytics/finstab/orfr, выпуск новее README сводного файла → перенос) и раз в ISO-неделю `collect_data.py` (COLLECT_STRICT=1:
  блок с ошибкой — книга прежняя; сравнение по содержимому листов); изменилось → `inputs_sync.py push` и сразу задача ruble.
  У файлов inputs_sync есть владелец: сводный ОРФР, «Данные для модели экспортеров», raw/bonds, считалка (её пишет задача ruble и
  отправляет push) — vm (Mac их забирает `pull`
  в push_inputs.sh и не отправляет), остальное — mac. raw/ модели экспортеров (кэш 1-НОМ, кредиты ЦБ — обновляются раз в 20 дн.)
  на машине лежит на диске (засеян с Mac 02.12).
- На Mac остаются: macro (листы пользователя → update_macro.py → publish macro — только по словам «обновил прогнозы»), правка
  книги доходностей (перед правкой `./publish.sh yield --pull`).
- Пакеты машины — `requirements-vm.txt` репозитория инфляции (uv: `~/.uvtool/bin/uv pip install --python ~/venv/bin/python …`).

## Облачная машина расчётов `macro-calc` (шаг 3 — перенос расчётов; с 15.11.2026, расчёты пока не запущены)
`ssh macro-calc` (84.252.129.65, пользователь macro, ключ `~/.ssh/macro_calc_ed25519`). С 02.12.2026 у macro (расчёты, бот) НЕТ
sudo; администрирование — `ssh macro-calc-admin` (пользователь macroadm, тот же ключ, sudo без пароля; копия прежнего правила —
/home/macroadm/90-cloud-init-users.bak-20261202). macro может только запускать (start) site-job@*.service
(polkit `ops/vm/polkit/60-macro-site-jobs.rules`) и юниты кнопки бота (50-macro-bot-refresh.rules); юниты ставить через macroadm. Переносятся инфляция, графики
бюллетеней ЦБ, Мосбиржа (futoi, cny_volumes); остальное — на Mac. Секреты — Lockbox `macro-site-auth`, `algopack-token`
(читать по id). Подробно — CLAUDE.md папки «Инфляция», раздел «Облачная машина расчётов». Публикует всегда одна сторона.
Сайт на машине — одна копия `~/macroforecasts` (git, только чтение; `git pull --ff-only`; данные в ней не в git):
из неё публикуют moex и (после этапа 5) неделя, `SITE_DIR` в юнитах, `PUBLISHER_NAME=macro-calc` задан в юнитах явно.
`~/site_old` (бывшая мини-копия) — удалить после этапа 5. Сверка параллельного расчёта — `compare.json` рядом с результатом
(`compare_parallel.py --published --json`, повтор в чт 10:00, вручную `RECHECK_COMPARE=1`) — подробно в CLAUDE.md «Инфляции».

## Прочее
- Вкладка «ВВП» (`/gdp`, `/api/gdp`, `templates/gdp.html`, под входом; с 26.11.2026 в main; раздел `gdp` в publish.py →
  `data/gdp_activity.json`). Данные считает репозиторий andreynes/gdp (машина `~/gdp`, Mac `~/Desktop/Совкомбанк/ВВП`, `run.sh`;
  см. его CLAUDE.md), источники — `data_scripts/gdp/README.md`.
- Вкладка «Кредит» (`/credit`, `/api/credit` ← `data/credit_money.json`, под входом; с 26.11.2026 в main) — расчёт в репо
  andreynes/credit (машина `~/credit`, Mac `~/Desktop/Совкомбанк/Кредит`, см. его CLAUDE.md), на сайт — `publish.sh credit`.
  Реальные ставки: основная — КС минус ожидания населения (inFOM); для сравнения — аналитики, предприятия, ИПЦ SAAR, ИПЦ г/г.
- Вкладка «Бюджет» (`/budget`, `/api/budget` ← `data/budget.json`, `templates/budget.html`, под входом; с 07.12.2026; раздел
  `budget` в publish.py, VM_SECTIONS). `data_scripts/budget.py fetch` (Mac, push_inputs.sh раз в 3 ч 9–21: «Краткая ежемесячная
  информация об исполнении» ФБ и консолидированного бюджета с minfin.gov.ru → `~/Desktop/Совкомбанк/Бюджет/minfin_{fb,kb}_month.xlsx`
  → inputs_sync `inputs/budget/`) и `build` (машина: `site_jobs.sh budget`, таймер `site-job@budget` каждый час 9:55–22:55;
  BUDGET_DIR=~/budget, ВВП — ~/gdp/raw/rosstat_vvp_kvartal.xlsx). Планы/оценка — `data_scripts/budget_plans.json` (ОНБНТП Минфина,
  править вручную осенью и после поправок в закон). Таблицы: факт 2019+, текущий год с начала года (г/г) и оценка, план; оборотные
  налоги и налоги на доходы в факте — сумма строк файла (у Минфина в плане без акциза на газ и прибыли по СРП). Расходы по
  разделам Минфин публикует только по 2021 г. — их нет. Вывод детерминирован (без времени сборки).
  С 07.12 ещё `minfin_ngd.xlsx` («Сведения о… НГД», fedbud/oil; выходят ~3-го числа): ряд НГД ФБ продлевается месяцами после
  полного исполнения (extend_og; last_month — последний полный месяц, og_last_month — последний НГД; в таблице — `ytd_ext`).
  Под таблицей ФБ — предпосылки (`table.assumptions`): Urals (книга НГД NGD_DIR, лист «Месячные», пустой месяц — среднее
  «Нефть_дневная»), курс (ruble_fx.json), рост ВВП (Росстат, лист 9), номинальный ВВП; план — `assumptions` в budget_plans.json (ОНБНТП табл. 2.2.1).
  Строка ФБ «Структурный первичный дефицит (Минфин)» (с 23.12.2026) — только данные Минфина из ОНБНТП: `struct_primary_bal` в
  budget_plans.json (млрд и % ВВП Минфина; факт 2023–2025, оценка, план; LTM нет; 2019–2022 пусто) — обновлять с новыми ОНБНТП.
  Строки разбивки без плана (у консолидированного: взносы, НДС, НДФЛ, прибыль) свёрнуты под родителем, раскрываются кнопкой.
  С 07.12 в таблицах вместо «с начала года» — столбец LTM (12 мес. по последний месяц исполнения; % ВВП — к ВВП за 4 кв.; г/г — к LTM
  год назад; предпосылки — среднее за те же 12 мес.). Раздел ЧТОГУ (`chtogu` в budget.json): «Обзор банковской системы» ЦБ —
  файл проекта «Кредит» `CREDIT_RAW/survey.xlsx` (машина ~/credit/raw, его обновляет задача credit), остаток и операции.
- Вкладка «Потребактивность» (`/consumer`, `/api/consumer`, `templates/consumer.html`, под входом; с 26.11.2026 в main; раздел
  `consumer` в publish.py → `data/consumer_activity.json`). Расчёт — andreynes/consumer (машина `~/consumer`, Mac
  `~/Desktop/Совкомбанк/Потребление`, `build.py`; СберИндекс — CSV через бота).
- `models/taylor_rule` — модель «Модели ЦБ» → `data/cbr_models.json` (см. README_RU.md).
- `data_scripts/`, `data/*.json` (рубль, НГД и т.п.) — другие разделы; обновляются `data_scripts/update_ruble_tab.sh`, на сайт — `publish.sh`.

## Данные остальных вкладок (Python: `/Users/andrejkrylov/anaconda3/bin/python3`)
| Вкладка | Данные | Кто пишет |
|---|---|---|
| Макропрогнозы `/` | лист `main` в `macro_main_linked.xlsx` | `data_scripts/update_macro.py` из листов пользователя (cpi, gdp, key_rate, usdrub, eurrub, cnyrub, FX add) — их НЕ перезаписывать |
| Прогнозы аналитиков | `analyst_forecasts.xlsx` | выгрузка Google Sheet `16sNSTaFOL3SmIlTUMGBWGUztAmlizwdsm8-FEAU1p6g/export?format=xlsx` |
| Модели ЦБ `/cbr-models` | `data/cbr_models.json` | `models/taylor_rule/src/export_site.py` — запускать ПОСЛЕ каждого update_macro.py |
| НГД `/ngd` | `data/ngd_dashboard.json` | `~/Desktop/Совкомбанк/НГД/ngd_model.py` |
| Рубль `/ruble` (с 02.12 считает машина) | `data/ruble_page.json` (декомпозиция, баланс потоков, пересмотр, снимок; `/api/ruble/page`) + `data/ruble_fx.json`, `futoi_households.json`, `cny_volumes.json`, `exporters_need.json`, `oil_exports.json`, `cbr_fx_ops.json` | конвейер ниже |

## Вкладка «Рубль» — конвейер `bash data_scripts/update_ruble_tab.sh [--publish]` (`--deploy` — старое имя того же)
1. `update_fx.py --model RMM` → `ruble_fx.json`: факт ЦБ; текущий месяц — MTD, если прошло >10 дней (`MTD_MIN_DAYS`);
   прогноз — RMM лист RUB стр. 273 (EUR/CNY через BoP_monthly).
2. `update_ruble_data.py --model RMM --orfr <сводный ОРФР>` → `data/ruble_page.json` (блоки RUB_*). Снимок RUB_SNAPSHOT
   (19.11.2026; дату задаёт `--today ГГГГ-ММ-ДД`) меняется ТОЛЬКО с `--new-snapshot` по прямой просьбе.
3. `update_futoi.py`, 4. `update_cny_volumes.py` — ALGOPACK (кэш `data/cache/`).
5–6. `~/Desktop/Совкомбанк/Рубль/Модель экспортеров/need_model.py`, `oil_exports.py`.
5а. `fx_sales_ratio.py` (там же) → `data/fx_sales_ratio.json` — график «Продажи валюты нефин. компаниями и доля от экспорта (лаг 1,5 мес.)» (столбцы S всего; линии: оценка доли продажи экспортерами вкл. посредников = exporters_share(), K_lag, доля 29; после экспортеров;
   `/api/ruble/fx_sales_ratio`, в разделе publish `ruble`).
7. `update_cbr_fx_ops.py` → `cbr_fx_ops.json` (факт ЦБ flikvid; прогноз БП — `forecast.bp_ops_forecast`; текущий месяц —
   Urals/Brent/курс MTD; `FNB_INVEST` — с 08.12.2026 чистые вложения ФНБ за текущее полугодие из ngd_dashboard.json, как на НГД). 8. проверка NaN. 9. (`--publish`) `./publish.sh ruble`.
Новый ОРФР ЦБ (~10-го числа) с 02.12.2026 забирает машина (`update_orfr.py --auto`); вручную — `update_orfr.py <файл>` → шаг 2.
14.11.2026 пользователь сказал из «рублёвой» сессии «пока ничего не выкладывать» — `--publish` (бывш. `--deploy`) только по явной просьбе.

## Правила для данных
- В JSON не должно быть NaN (JSON.parse падает → пустой график). Проверка — в update_ruble_tab.sh и publish.sh.
- Токен ALGOPACK: `~/.config/moex/algopack_token` (chmod 600). Не печатать; в curl — через stdin (`-H @-`).
  apim.moex.com, tbank.ru — системным curl (российский УЦ); TLS-проверку не отключать.
- Подписи под заголовками графиков ≤ 5 строк; на графиках «Рубля» кнопка «Скачать PNG» (`addPngButtons`).
- Локально `python app.py` слушает порт 5050 (переменная `PORT`).
