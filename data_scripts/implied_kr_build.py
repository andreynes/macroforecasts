"""Вкладка «ОФЗ»: вменённая траектория ключевой ставки из свопов IRS KEYRATE -> data/implied_kr.json.

Расчёт — implied_kr.py (репозиторий «Ликвидность», LIQ_DIR): ЦБ меняет КС только в даты заседаний, ставки между
уже принятыми решениями ЦБ и горизонтом подбираются МНК так, чтобы справедливые ставки свопов совпали с
котировками (Andromeda/Эйлер, IRS RUB vs KEYRATE) — котировки обновляет пользователь вручную (в отличие от
остальных файлов вкладки, скриптом не качаются), см. LIQ_DIR/data/irs_keyrate.json.
Горизонт — конец года через два от сегодняшнего (т.е. «T+2 года», не фиксированная дата).

    python data_scripts/implied_kr_build.py   # на Mac, перед ./publish.sh yield (раздел «yield» публикует эту вкладку)
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("SITE_DIR") or os.path.dirname(HERE)
LIQ_DIR = os.environ.get("LIQ_DIR") or "/Users/andrejkrylov/Desktop/Совкомбанк/Ликвидность/Сборка"
OUT = os.path.join(SITE, "data", "implied_kr.json")


def log(msg):
    print(msg, flush=True)


def build():
    sys.path.insert(0, LIQ_DIR)
    import implied_kr as K

    quotes = K.load_quotes()
    as_of = max(quotes)
    horizon = dt.date(dt.date.fromisoformat(as_of).year + 2, 12, 31).isoformat()
    r = K.implied_path(as_of, horizon, quotes)
    now = [[as_of, r["keyrate"], True, True]] + [[p["effective"], p["rate"], p["approved"], p["known"]] for p in r["path"]]

    ago_date = max((d for d in quotes if d <= (dt.date.fromisoformat(as_of) - dt.timedelta(days=30)).isoformat()),
                   default=None)
    ago = None
    if ago_date:
        ra = K.implied_path(ago_date, horizon, quotes)
        ago = [[ago_date, ra["keyrate"], True, True]] + \
              [[p["effective"], p["rate"], p["approved"], p["known"]] for p in ra["path"]]

    out = {"as_of": as_of, "horizon": horizon, "fit_bp": r["fit_bp"], "tenors": r["tenors"],
           "now": now, "ago_date": ago_date, "ago": ago,
           "source": "Мосбиржа IRS KEYRATE (Andromeda/Эйлер); календарь заседаний и история КС — cbr.ru"}
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else None
    if old == text:
        log(f"implied_kr.json не изменился (данные по {as_of})")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    log(f"Обновлено: {OUT} — по {as_of}, горизонт {horizon}, ошибка подгонки (б.п.) {r['fit_bp']}")


if __name__ == "__main__":
    build()
