#!/bin/bash
# Вкладки сайта, которые считает облачная машина macro-calc (02.12.2026, по просьбе пользователя: «чтобы всё максимально
# автономно обновлялось в облаке»). Запуск — systemd: site-job@<задача>.service / .timer (юниты — ops/vm/systemd/).
#
#   bash ops/vm/site_jobs.sh analysts     # «Прогнозы аналитиков»: выгрузка Google-таблицы
#   bash ops/vm/site_jobs.sh cbr_models   # «Модели ЦБ»: данные ЦБ/Росстата + книга макропрогноза из бакета (раз в день
#                                          и после каждой новой книги «Макропрогнозов»)
#   bash ops/vm/site_jobs.sh yield        # «Прогноз доходностей»/«ОФЗ»: дописать КБД Мосбиржи и FRMAX ЦБ в книгу
#
# Схема у всех: забрать из бакета текущие файлы раздела (publish.sh --pull: бакет — источник правды, в нём и то, что
# опубликовано с Mac) → пересчитать → если файлы раздела изменились — publish.sh <раздел>, иначе ничего не публиковать.
# Окружение (задаётся в юните): SITE_DIR, PY, YC, PUBLISH_AUTH=instance, SITE_AUTH_LOCKBOX_ID, PUBLISHER_NAME.
set -uo pipefail
JOB="${1:?задача: analysts | cbr_models | yield}"
SITE="${SITE_DIR:-$HOME/macroforecasts}"
PY="${PY:-$HOME/venv/bin/python}"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/site_jobs"; mkdir -p "$STATE"
cd "$SITE" || exit 1
exec 9>"$STATE/$JOB.lock"; flock -n 9 || { echo "⏭ $JOB уже идёт — пропускаю"; exit 0; }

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
  curl -sfL -m 300 -o "$tmp" "https://docs.google.com/spreadsheets/d/16sNSTaFOL3SmIlTUMGBWGUztAmlizwdsm8-FEAU1p6g/export?format=xlsx" \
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
  ./publish.sh cbr_models --pull --extra excel/macro_main_linked.xlsx=macro_main_linked.xlsx || exit 1
  key="$(TZ=Europe/Moscow date +%F) $(sha256sum macro_main_linked.xlsx | cut -c1-16)"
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
*) echo "неизвестная задача: $JOB"; exit 2 ;;
esac
