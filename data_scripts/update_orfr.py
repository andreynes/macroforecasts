"""Переносит новый выпуск «Обзора рисков финансовых рынков» ЦБ (ORFR_ГГГГ-М.xlsx) в сводный файл
«Рубль/Операции на валютном рынке (ОРФР, сводно).xlsx», который читает график «Баланс потоков» вкладки «Рубль».

Листы сводного файла, которые есть в новом выпуске, заменяются целиком (значения, без формул); листы, которых в
выпуске нет (например, «РВ продажи 29 экспортеров» — ЦБ перестал их публиковать с ноября 2026 г.), остаются как были.
В «РВ USD, EUR, CNY» оставляются только будние дни (как в прежней сетке). На листе README обновляется источник.
Перед записью делается копия сводного файла рядом: «… .bak.xlsx».

Запуск:
  python data_scripts/update_orfr.py ~/Downloads/ORFR_2026-11.xlsx
  (затем — data_scripts/update_ruble_data.py, чтобы пересчитать «Баланс потоков», и деплой)
  python data_scripts/update_orfr.py --auto
  (облачная машина, site_jobs.sh exporters, с 02.12.2026: страница ЦБ https://www.cbr.ru/analytics/finstab/orfr/ —
  один запрос; если там выпуск новее того, что в сводном файле (README), — скачать его и перенести; иначе ничего)
Сводный файл — в папке RUB_DIR (по умолчанию — папка «Рубль» на Mac).
"""
import datetime as dt
import os
import re
import shutil
import sys

import tempfile
import time
import urllib.request

import openpyxl

RUB_DIR = os.environ.get("RUB_DIR") or "/Users/andrejkrylov/Desktop/Совкомбанк/Рубль"
SVOD = os.path.join(RUB_DIR, "Операции на валютном рынке (ОРФР, сводно).xlsx")
ORFR_PAGE = "https://www.cbr.ru/analytics/finstab/orfr/"
UA = {"User-Agent": "Mozilla/5.0"}
MONTHS_GEN = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
              "ноябрь", "декабрь"]


def main(new_path, svod=SVOD):
    tag = os.path.basename(new_path)
    shutil.copy2(svod, svod.replace(".xlsx", ".bak.xlsx"))
    s = openpyxl.load_workbook(svod)
    n = openpyxl.load_workbook(new_path, data_only=True)
    updated, kept = [], []
    for name in list(s.sheetnames):
        if name == "README":
            continue
        if name not in n.sheetnames:
            kept.append(name)
            continue
        idx = s.sheetnames.index(name)
        s.remove(s[name])
        ws = s.create_sheet(name, idx)
        for r in n[name].iter_rows(values_only=True):
            if name == "РВ USD, EUR, CNY":
                d = next((v for v in r if isinstance(v, dt.datetime)), None)
                if d is not None and d.weekday() >= 5:
                    continue
            ws.append(list(r))
        updated.append(name)

    m = re.search(r"(\d{4})-(\d{1,2})", tag)
    period = f"{MONTHS_GEN[int(m.group(2)) - 1]} {m.group(1)}" if m else "новый выпуск"
    rd = s["README"]
    for row in rd.iter_rows():
        v = row[0].value
        if v in updated and len(row) > 1:
            row[1].value = tag
        elif isinstance(v, str) and v.startswith("ORFR_") and "(" in v:
            row[0].value = f"{tag} ({period}); листы, которых в нём нет, — из прежних выпусков (см. таблицу ниже)"
        elif isinstance(v, str) and v.startswith("Обновлено "):
            row[0].value = (f"Обновлено {dt.date.today()} из {tag}. «РВ USD, EUR, CNY»: ряд дневной календарный, "
                            "оставлены только рабочие дни (как в прежней сетке).")
    s.save(svod)
    print(f"{svod}\n  обновлены из {tag}: {', '.join(updated)}\n  оставлены прежними: {', '.join(kept) or '—'}")


def period(name):
    """(год, месяц) выпуска по имени файла; «ORFR_2025-12_2026-01.xlsx» — по последнему месяцу."""
    ps = re.findall(r"(20\d\d)-(\d{1,2})", name)
    return (int(ps[-1][0]), int(ps[-1][1])) if ps else None


def applied(svod=SVOD):
    """Выпуски, уже перенесённые в сводный файл (столбец «Источник» на листе README)."""
    s = openpyxl.load_workbook(svod, read_only=True)
    tags = {str(r[1]) for r in s["README"].iter_rows(values_only=True) if len(r) > 1 and str(r[1]).startswith("ORFR_")}
    s.close()
    return tags


def auto(svod=SVOD):
    html = urllib.request.urlopen(urllib.request.Request(ORFR_PAGE, headers=UA), timeout=60).read().decode("utf-8", "ignore")
    links = {}
    for fid, name in re.findall(r'href="/Collection/Collection/File/(\d+)/(ORFR_[^"/]+\.xlsx)"', html):
        if period(name):
            links[name] = int(fid)
    if not links:
        raise SystemExit("⛔ на странице ЦБ не нашлось ни одного выпуска ORFR_*.xlsx — разметка изменилась?")
    name = max(links, key=lambda n: (period(n), links[n]))
    have = applied(svod)
    newest_have = max((period(t) for t in have if period(t)), default=None)
    if name in have or (newest_have and period(name) <= newest_have):
        print(f"ОРФР: новых выпусков нет (последний на сайте ЦБ — {name}, в сводном файле — до {newest_have[0]}-{newest_have[1]:02d})")
        return False
    time.sleep(2)
    url = f"https://www.cbr.ru/Collection/Collection/File/{links[name]}/{name}"
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, name)
        data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
        if data[:2] != b"PK":
            raise SystemExit(f"⛔ {url}: скачалась не книга Excel ({len(data)} байт)")
        with open(path, "wb") as f:
            f.write(data)
        print(f"ОРФР: новый выпуск {name}")
        main(path, svod)
    return True


if __name__ == "__main__":
    if sys.argv[1:2] == ["--auto"]:
        auto()
        sys.exit(0)
    if len(sys.argv) < 2:
        raise SystemExit("Укажите путь к выпуску ЦБ: python data_scripts/update_orfr.py ~/Downloads/ORFR_2026-11.xlsx")
    main(os.path.expanduser(sys.argv[1]))
