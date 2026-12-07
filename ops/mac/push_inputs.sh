#!/bin/bash
# Mac → бакет: входные книги «Рубля» и «НГД» (и обратно — файлы, которые пишет машина) (launchd com.andrejkrylov.inputs-push, каждые 15 мин; 02.12.2026).
# Считает и публикует эти вкладки облачная машина (ops/vm/site_jobs.sh ngd|ruble), книги берёт из бакета.
# Плюс сообщения Минфина о ФНБ (машине minfin.gov.ru не отвечает): со 2-го по 8-й рабочий день, пока нет сообщения
# за прошлый месяц, не чаще раза в 6 часов и только 11–20 ч — поиск на сайте Минфина, новые сообщения — в кэш .fnb_cache.
# Плюс файлы Минфина для вкладки «Бюджет» (data_scripts/budget.py fetch, раз в 3 часа днём; 07.12.2026).
# Лог — ~/Library/Logs/macro_inputs_push.log.
SITE="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${PY:-/Users/andrejkrylov/anaconda3/bin/python3}"
NGD="${NGD_DIR:-/Users/andrejkrylov/Desktop/Совкомбанк/НГД}"
export YC="${YC:-/Users/andrejkrylov/yandex-cloud/bin/yc}"
export PATH="/Users/andrejkrylov/yandex-cloud/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
STAMP="$HOME/.config/macro/fnb_last_check"
{
  H=$((10#$(date +%H)))
  if [ "$H" -ge 11 ] && [ "$H" -le 20 ] && [ -z "$(find "$STAMP" -mmin -360 2>/dev/null)" ]; then
    if (cd "$NGD" && "$PY" fnb_minfin.py --should-check >/dev/null 2>&1); then
      touch "$STAMP"
      echo "[$(date '+%F %T')] ФНБ: $(cd "$NGD" && "$PY" fnb_minfin.py --check 2>&1 | tail -1)"
    fi
  fi
  # «Бюджет»: файлы Минфина об исполнении бюджетов (машине minfin.gov.ru не отвечает) — 9–21 ч, не чаще раза в 3 часа
  BSTAMP="$HOME/.config/macro/budget_last_fetch"
  if [ "$H" -ge 9 ] && [ "$H" -le 21 ] && [ -z "$(find "$BSTAMP" -mmin -180 2>/dev/null)" ]; then
    touch "$BSTAMP"
    BOUT=$("$PY" "$SITE/data_scripts/budget.py" fetch 2>&1 | grep -v -i warn | grep -v "parser.parse")
    echo "$BOUT" | grep -q "обновлено: 0$" || { echo "[$(date '+%F %T')] Бюджет:"; echo "$BOUT"; }
  fi
  OUT=$("$PY" "$SITE/data_scripts/inputs_sync.py" push 2>&1)
  if ! echo "$OUT" | grep -q "^Отправлено книг: 0$"; then echo "[$(date '+%F %T')]"; echo "$OUT"; fi
  # обратно — файлы, которые пишет машина (сводный ОРФР, данные модели экспортеров, raw/bonds): копия на Mac
  OUT=$("$PY" "$SITE/data_scripts/inputs_sync.py" pull 2>&1)
  if ! echo "$OUT" | grep -q "изменилось 0$"; then echo "[$(date '+%F %T')] с машины:"; echo "$OUT"; fi
} >> "$HOME/Library/Logs/macro_inputs_push.log" 2>&1
