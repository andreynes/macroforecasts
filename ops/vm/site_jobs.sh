#!/bin/bash
# Вкладки сайта, которые считает облачная машина macro-calc (02.12.2026, по просьбе пользователя: «чтобы всё максимально
# автономно обновлялось в облаке»). Запуск — systemd: site-job@<задача>.service / .timer (юниты — ops/vm/systemd/).
#
#   bash ops/vm/site_jobs.sh analysts     # «Прогнозы аналитиков»: выгрузка Google-таблицы
#   bash ops/vm/site_jobs.sh cbr_models   # «Модели ЦБ»: данные ЦБ/Росстата + книга макропрогноза из бакета (раз в день
#                                          и после каждой новой книги «Макропрогнозов»)
#   bash ops/vm/site_jobs.sh yield        # «Прогноз доходностей»/«ОФЗ»: дописать КБД Мосбиржи и FRMAX ЦБ в книгу
#   bash ops/vm/site_jobs.sh ngd          # «НГД»: ngd_model.py (~/ngd) по входным книгам из бакета
#   bash ops/vm/site_jobs.sh ruble        # «Рубль»: update_ruble_tab.sh без Мосбиржи (~/rub — RMM, ОРФР, модель экспортеров)
#   bash ops/vm/site_jobs.sh exporters    # по будням 10:20: новый выпуск ОРФР ЦБ (update_orfr.py --auto) и раз в неделю —
#                                          collect_data.py модели экспортеров; что-то изменилось → в бакет и сразу «Рубль»
#   bash ops/vm/site_jobs.sh budget       # «Бюджет»: файлы Минфина из бакета (их шлёт Mac) → data_scripts/budget.py build
#   ngd и ruble: таймер каждый час; считают, если пришли новые входные книги (Mac шлёт их сам — inputs_sync.py push) или
#   ещё не считали в этой половине дня (до/после 16:00 — курс ЦБ на завтра); общая блокировка — у них общие файлы НГД.
#
# Схема у всех: забрать из бакета текущие файлы раздела (publish.sh --pull: бакет — источник правды, в нём и то, что
# опубликовано с Mac) → пересчитать → если файлы раздела изменились — publish.sh <раздел>, иначе ничего не публиковать.
# Окружение (задаётся в юните): SITE_DIR, PY, YC, PUBLISH_AUTH=instance, SITE_AUTH_LOCKBOX_ID, PUBLISHER_NAME.
set -uo pipefail
JOB="${1:?задача: analysts | cbr_models | yield | ngd | ruble | exporters | budget}"
SITE="${SITE_DIR:-$HOME/macroforecasts}"
PY="${PY:-$HOME/venv/bin/python}"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/site_jobs"; mkdir -p "$STATE"
cd "$SITE" || exit 1
exec 9>"$STATE/$JOB.lock"; flock -n 9 || { echo "⏭ $JOB уже идёт — пропускаю"; exit 0; }
export NGD_DIR="${NGD_DIR:-$HOME/ngd}" RUB_DIR="${RUB_DIR:-$HOME/rub}" BUDGET_DIR="${BUDGET_DIR:-$HOME/budget}"
# ngd/ruble: входные книги из бакета + решение, считать ли (метка: день, половина дня, отпечаток книг)
inputs_due() {   # $1 — задача; печатает метку, возвращает 1, если в этой половине дня с этими книгами уже считали
  "$PY" data_scripts/inputs_sync.py pull || return 2
  local half=am; [ "$(TZ=Europe/Moscow date +%H)" -ge 16 ] && half=pm
  KEY="$(TZ=Europe/Moscow date +%F)-$half-$(cat "${XDG_STATE_HOME:-$HOME/.local/state}/inputs_pull.json" 2>/dev/null | sha256sum | cut -c1-12)"
  [ "$(cat "$STATE/$1.done" 2>/dev/null)" != "$KEY" ]
}

files() { "$PY" - "$1" <<'PY'
import sys; sys.path.insert(0, "data_scripts")
import publish as P
print("\n".join(P.SECTIONS[sys.argv[1]]["files"].values()))
PY
}
digest() { files "$1" | while read -r f; do [ -f "$f" ] && sha256sum "$f"; done; }
publish_if_changed() {   # $1 — раздел, $2 — отпечаток файлов до расчёта
  if [ "$(digest "$1")" = "$2" ]; then echo "Данные «$1» не изменились — публиковать нечего."; return 0; fi
  ./publish.sh "$1"
}

case "$JOB" in
analysts)
  ./publish.sh analysts --pull || exit 1
  before=$(digest analysts)
  tmp=$(mktemp --suffix=.xlsx)
  curl -sfL -m 300 --retry 3 --retry-delay 20 --retry-all-errors -o "$tmp" "https://docs.google.com/spreadsheets/d/16sNSTaFOL3SmIlTUMGBWGUztAmlizwdsm8-FEAU1p6g/export?format=xlsx" \
    || { echo "⛔ Google-таблица не скачалась"; rm -f "$tmp"; exit 1; }
  sz=$(stat -c %s "$tmp")
  if [ "$sz" -lt 50000 ] || [ "$(head -c 2 "$tmp")" != "PK" ]; then
    echo "⛔ скачалась не книга ($sz байт) — оставляю прежнюю"; rm -f "$tmp"; exit 1
  fi
  # Google при каждой выгрузке пишет в xlsx новое время создания — сравниваем содержимое листов, а не байты
  same=$("$PY" - "$tmp" analyst_forecasts.xlsx <<'PY'
import sys, pandas as pd
a, b = (pd.read_excel(p, sheet_name=None, header=None) for p in sys.argv[1:3])
print(int(a.keys() == b.keys() and all(a[k].equals(b[k]) for k in a)))
PY
)
  if [ "$same" = 1 ]; then echo "Таблица аналитиков не изменилась — публиковать нечего."; rm -f "$tmp"; exit 0; fi
  mv "$tmp" analyst_forecasts.xlsx && chmod 644 analyst_forecasts.xlsx
  publish_if_changed analysts "$before"
  ;;
cbr_models)
  # прогноз «Макропрогнозов» — из бакета (его публикует Mac); код модели — из git, её data/raw в git тоже есть:
  # после расчёта возвращаем их к версии из git, чтобы git pull на машине не упирался в локальные правки
  # таймер — каждый час: считаем раз в день и сразу после новой публикации «Макропрогнозов» с Mac
  ./publish.sh cbr_models --pull --extra excel/macro_main_linked.xlsx=macro_main_linked.xlsx \
    --extra data/gdp_activity.json=data/gdp_activity.json || exit 1  # разрыв выпуска — с вкладки «ВВП»
  key="$(TZ=Europe/Moscow date +%F) $(cat macro_main_linked.xlsx data/gdp_activity.json | sha256sum | cut -c1-16)"
  if [ "$(cat "$STATE/cbr_models.done" 2>/dev/null)" = "$key" ]; then
    echo "Сегодня уже посчитано с этой книгой макропрогноза — пропускаю."; exit 0
  fi
  before=$(digest cbr_models)
  git checkout -q -- models/taylor_rule/data 2>/dev/null
  RC=0
  ( cd models/taylor_rule && "$PY" src/download_data.py && "$PY" src/export_site.py ) || RC=1
  git checkout -q -- models/taylor_rule/data 2>/dev/null
  [ "$RC" = 0 ] || { echo "⛔ расчёт «Моделей ЦБ» не прошёл — не публикую"; exit 1; }
  publish_if_changed cbr_models "$before" && echo "$key" > "$STATE/cbr_models.done"
  ;;
yield)
  ./publish.sh yield --pull || exit 1
  before=$(digest yield)
  "$PY" data_scripts/update_kbd.py || exit 1
  "$PY" data_scripts/update_frmax.py || exit 1
  publish_if_changed yield "$before"
  ;;
ngd|ruble)
  exec 8>"$STATE/rub_ngd.lock"; flock -w 2400 8 || { echo "⏭ другая задача Рубль/НГД идёт слишком долго"; exit 0; }
  inputs_due "$JOB"; rc=$?
  [ "$rc" = 2 ] && { echo "⛔ входные книги из бакета не забраны — не считаю"; exit 1; }
  [ "$rc" = 1 ] && { echo "В эту половину дня с этими книгами уже посчитано — пропускаю."; exit 0; }
  if [ "$JOB" = ngd ]; then
    ./publish.sh ngd --pull || exit 1
    before=$(digest ngd)
    ( cd "$NGD_DIR" && "$PY" ngd_model.py ) || { echo "⛔ ngd_model.py не прошёл — не публикую"; exit 1; }
  else
    ./publish.sh ruble --pull --extra excel/macro_main_linked.xlsx=macro_main_linked.xlsx || exit 1
    before=$(digest ruble)
    SKIP_MOEX=1 SITE_DIR="$SITE" PY="$PY" bash data_scripts/update_ruble_tab.sh || { echo "⛔ расчёт «Рубля» с ошибками — не публикую"; exit 1; }
    "$PY" data_scripts/inputs_sync.py push || echo "⚠ считалка доли продаж не отправлена в бакет (копия для Mac)"
  fi
  publish_if_changed "$JOB" "$before" && echo "$KEY" > "$STATE/$JOB.done"
  ;;
exporters)
  # Сводный ОРФР и «Данные для модели экспортеров» пишет машина (inputs_sync: владелец vm — Mac их только забирает)
  EXP="$RUB_DIR/Модель экспортеров"
  SVOD="$RUB_DIR/Операции на валютном рынке (ОРФР, сводно).xlsx"
  OUT="$EXP/Данные для модели экспортеров.xlsx"
  exec 8>"$STATE/rub_ngd.lock"; flock -w 2400 8 || { echo "⏭ другая задача Рубль/НГД идёт слишком долго"; exit 0; }
  "$PY" data_scripts/inputs_sync.py pull || { echo "⛔ входные книги из бакета не забраны — не считаю"; exit 1; }
  ( cd "$EXP" && git pull -q --ff-only ) || echo "⚠ git pull модели экспортеров не прошёл — считаю прежним кодом"
  RC=0; changed=0
  s0=$(sha256sum "$SVOD")
  "$PY" data_scripts/update_orfr.py --auto || { echo "⛔ проверка ОРФР не прошла"; RC=1; }
  [ "$(sha256sum "$SVOD")" != "$s0" ] && { changed=1; orfr_new=1; }
  week=$(TZ=Europe/Moscow date +%G-W%V)
  if [ "${orfr_new:-0}" = 1 ] || [ "$(cat "$STATE/exporters.done" 2>/dev/null)" != "$week" ] || [ "${FORCE:-0}" = 1 ]; then
    prev="$STATE/exporters_prev.xlsx"; cp -p "$OUT" "$prev"
    if ( cd "$EXP" && COLLECT_STRICT=1 "$PY" collect_data.py ); then
      echo "$week" > "$STATE/exporters.done"
      # книга пишется заново при каждом запуске (время создания внутри) — сравниваем содержимое листов
      same=$("$PY" - "$prev" "$OUT" <<'PY'
import sys, pandas as pd
a, b = (pd.read_excel(p, sheet_name=None, header=None) for p in sys.argv[1:3])
print(int(a.keys() == b.keys() and all(a[k].equals(b[k]) for k in a)))
PY
)
      if [ "$same" = 1 ]; then cp -p "$prev" "$OUT"; echo "Данные модели экспортеров не изменились."; else changed=1; fi
    else
      echo "⛔ collect_data.py с ошибками — «Данные для модели экспортеров» прежние"; cp -p "$prev" "$OUT"; RC=1
    fi
  fi
  if [ "$changed" = 1 ]; then
    "$PY" data_scripts/inputs_sync.py push || RC=1        # на машине — только её файлы (ОРФР, данные экспортеров, raw/bonds)
    flock -u 8
    rm -f "$STATE/ruble.done"
    bash "$0" ruble || RC=1                                # «Рубль» сразу по новым данным
  fi
  exit $RC
  ;;
budget)
  # исполнение бюджетов — файлы Минфина (Mac: budget.py fetch → inputs_sync push); планы — data_scripts/budget_plans.json (git);
  # ВВП — ~/gdp/raw/rosstat_vvp_kvartal.xlsx (раздел «ВВП»). Вывод детерминирован: нет новых данных — публиковать нечего.
  mkdir -p "$BUDGET_DIR"
  "$PY" data_scripts/inputs_sync.py pull || { echo "⛔ файлы Минфина из бакета не забраны — не считаю"; exit 1; }
  ./publish.sh budget --pull || exit 1
  before=$(digest budget)
  "$PY" data_scripts/budget.py build || { echo "⛔ budget.py build не прошёл — не публикую"; exit 1; }
  publish_if_changed budget "$before"
  ;;
*) echo "неизвестная задача: $JOB"; exit 2 ;;
esac
