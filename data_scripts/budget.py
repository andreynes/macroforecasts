"""Вкладка «Бюджет»: исполнение федерального и консолидированного бюджетов (Минфин) + планы (budget_plans.json).

    python data_scripts/budget.py fetch   # Mac: файлы Минфина → BUDGET_DIR (машине minfin.gov.ru отвечает 503);
                                          # в бакет их отправляет inputs_sync.py push (раздел inputs/budget/)
    python data_scripts/budget.py build   # машина (site_jobs.sh budget): BUDGET_DIR + ВВП Росстата + планы → data/budget.json

Источники:
  - «Краткая ежемесячная информация об исполнении федерального бюджета» (млрд руб., накоплено с начала года, с 2011 г.;
    последний месяц бывает предварительным — «окт.26 **») — https://minfin.gov.ru/ru/statistics/fedbud/
  - то же по консолидированному бюджету РФ и государственных внебюджетных фондов — https://minfin.gov.ru/ru/statistics/conbud/
  - пресс-релиз «Предварительная оценка исполнения федерального бюджета за январь-…» (minfin.gov.ru/ru/press-center) —
    выходит на день-два раньше файла выше; доходы/НГД/ненефтегазовые доходы/расходы/дефицит за ещё не отчитанный полностью
    месяц (11.12.2026): продлевает ряд федерального бюджета, как НГД из «Сведений…» ниже, пока файл не обновится;
  - номинальный ВВП по кварталам — Росстат, файл раздела «ВВП» (GDP_RAW; на машине ~/gdp/raw/rosstat_vvp_kvartal.xlsx);
  - планы/оценки и ВВП на плановые годы — budget_plans.json (ОНБНТП Минфина; обновлять вручную, см. _comment в файле).
Годовой факт = накопленный итог за декабрь. Расходы по разделам Минфин публикует только по 2021 г. — на вкладке их нет.
Вывод детерминирован (без времени сборки): не изменились данные — файл байт в байт прежний, публиковать нечего.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("SITE_DIR") or os.path.dirname(HERE)
ON_VM = os.environ.get("PUBLISH_AUTH") == "instance"
BUDGET_DIR = os.environ.get("BUDGET_DIR") or (os.path.expanduser("~/budget") if ON_VM
                                               else "/Users/andrejkrylov/Desktop/Совкомбанк/Бюджет")
GDP_RAW = os.environ.get("GDP_RAW") or (os.path.expanduser("~/gdp/raw/rosstat_vvp_kvartal.xlsx") if ON_VM
                                        else "/Users/andrejkrylov/Desktop/Совкомбанк/ВВП/raw/rosstat_vvp_kvartal.xlsx")
PLANS = os.path.join(HERE, "budget_plans.json")
NGD_INPUTS = os.path.join(os.environ.get("NGD_DIR") or (os.path.expanduser("~/ngd") if ON_VM
                                                       else "/Users/andrejkrylov/Desktop/Совкомбанк/НГД"),
                          "НГД_входные_данные.xlsx")
CREDIT_RAW = os.environ.get("CREDIT_RAW") or (os.path.expanduser("~/credit/raw") if ON_VM
                                               else os.path.expanduser("~/Desktop/Совкомбанк/Кредит/raw"))
OUT = os.path.join(SITE, "data", "budget.json")

MINFIN = "https://minfin.gov.ru"
FILES = {  # имя в BUDGET_DIR: (страница Минфина, регулярное выражение ссылки на файл)
    "minfin_fb_month.xlsx": ("/ru/statistics/fedbud/", r'href="(/common/upload/library/[^"]*Prilozhenie_3_dannye[^"]*_mes\.xlsx)"'),
    "minfin_kb_month.xlsx": ("/ru/statistics/conbud/", r'href="(/common/upload/library/[^"]*Prilozhenie_8_dannye[^"]*_mesyats\.xlsx)"'),
    # «Сведения о формировании и использовании дополнительных НГД» — НГД месяца выходят в начале следующего месяца (вместе
    # с объявлением операций по бюджетному правилу), раньше полного исполнения: ими продлевается ряд НГД
    "minfin_ngd.xlsx": ("/ru/statistics/fedbud/oil/", r'href="(/common/upload/library/[^"]*Svedeniya_\d+\.xlsx)"'),
}
MON = {"янв": 1, "фев": 2, "мар": 3, "апр": 4, "май": 5, "мая": 5, "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10,
       "ноя": 11, "дек": 12}
PRESS_FILE = os.path.join(BUDGET_DIR, "minfin_fb_press.json")
PRESS_LIST_URL = MINFIN + "/ru/press-center/"
PRESS_TITLE_RE = re.compile(r"предварительная оценка исполнения федерального бюджета за январь-(\w+) (\d{4}) года")
NOM_MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
              "ноябрь", "декабрь"]

# код строки в файле Минфина → ключ (коды нормализуются: без точки в конце)
FB_CODES = {"1": "rev", "1.1": "og", "1.2": "nog", "1.2.1.1": "vat_dom", "1.2.1.2": "exc_dom", "1.2.1.3": "profit",
            "1.2.1.4": "ndfl", "1.2.2.1": "vat_imp", "1.2.2.2": "exc_imp", "1.2.2.3": "duties", "1.2.3": "other_nog",
            "2": "exp", "3": "bal", "3.1": "nog_bal", "4.1.2": "debt_dom_net", "4.1.6": "balances"}
KB_CODES = {"1": "rev", "1.1": "og", "1.2": "nog", "1.2.1": "vat", "1.2.2": "exc", "1.2.3": "profit", "1.2.4": "ndfl",
            "1.2.5": "duties", "1.2.6": "ins", "1.2.7": "other_nog", "2": "exp", "3": "bal", "3.1": "nog_bal"}


def log(msg):
    print(msg, flush=True)


# ---------------- чтение файлов Минфина ----------------

def read_month_book(path, codes):
    """{'months': ['2011-01', …], 'prelim': '2026-10' | None, 'cum': {ключ: [значения | None]}} — накоплено с начала года."""
    import openpyxl
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    hdr_i = next(i for i, r in enumerate(rows[:10]) if r and str(r[0] or "").startswith("№"))
    cols, prelim = [], None
    for j, h in enumerate(rows[hdr_i]):
        if j < 2 or h is None:
            continue
        if isinstance(h, (dt.date, dt.datetime)):
            cols.append((j, f"{h.year}-{h.month:02d}"))
            continue
        m = re.match(r"\s*([а-я]{3})[а-я]*\.?\s*(\d{2,4})\s*(\*+)?", str(h).lower())
        if m and m.group(1) in MON:
            y = int(m.group(2)) + (2000 if len(m.group(2)) == 2 else 0)
            cols.append((j, f"{y}-{MON[m.group(1)]:02d}"))
            if m.group(3):
                prelim = cols[-1][1]
    months = [c[1] for c in cols]
    if len(months) < 100 or months != sorted(months):
        raise ValueError(f"{os.path.basename(path)}: странная шапка ({len(months)} месяцев)")
    cum = {}
    for r in rows[hdr_i + 1:]:
        code = str(r[0] or "").strip().rstrip(".")
        if code in codes and codes[code] not in cum:
            cum[codes[code]] = [num(r[j]) if j < len(r) else None for j, _ in cols]
    miss = [k for k in ("rev", "og", "nog", "exp", "bal") if k not in cum]
    if miss:
        raise ValueError(f"{os.path.basename(path)}: нет строк {miss}")
    return {"months": months, "prelim": prelim, "cum": cum}


def read_ngd_book(path):
    """{'2026-11': 768.6, …} — «Нефтегазовые доходы, всего», млрд руб., по месяцу поступления (столбцы — даты)."""
    import openpyxl
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    hdr = next(r for r in rows[:15] if sum(isinstance(c, (dt.date, dt.datetime)) for c in r) > 12)
    tot = next(r for r in rows if str(r[0] or "").strip().lower().startswith("нефтегазовые доходы, всего"))
    out = {f"{h.year}-{h.month:02d}": num(tot[j]) for j, h in enumerate(hdr)
           if isinstance(h, (dt.date, dt.datetime)) and j < len(tot) and num(tot[j]) is not None}
    if len(out) < 24:
        raise ValueError(f"{os.path.basename(path)}: мало месяцев НГД ({len(out)})")
    return out


def extend_og(book, ngd):
    """Продлить НГД федерального бюджета месяцами, которых ещё нет в исполнении (накоплено с начала года = исполнение
    за прошлый месяц + НГД месяца; январь — сам НГД). Остальные ряды в этих месяцах — None. Возвращает добавленные месяцы."""
    ms, cum = book["months"], book["cum"]
    added = []
    m = shift(ms[-1], 1)
    while m in ngd:
        prev = None if m.endswith("-01") else cum["og"][-1]
        if not m.endswith("-01") and prev is None:
            break
        ms.append(m)
        for k in cum:
            cum[k].append(None)
        cum["og"][-1] = ngd[m] + (prev or 0.0)
        added.append(m)
        m = shift(m, 1)
    return added


def _fetch_text(url):
    return curl(url).decode("utf-8", "ignore")  # curl — см. ниже: сертификат Минфина, системный доверенный набор УЦ


def find_press_release():
    """(url, 'YYYY-MM') последнего пресс-релиза «Предварительная оценка исполнения федерального бюджета за январь-…»
    на minfin.gov.ru/ru/press-center — или None, если на первой странице ленты такого не нашлось."""
    html_ = _fetch_text(PRESS_LIST_URL)
    best = None
    for m in re.finditer(r'href="(/ru/press-center/\?id_4=[^"]+)"[^>]*>\s*([^<]{10,200})', html_):
        href, title = m.group(1), re.sub(r"\s+", " ", m.group(2)).strip().lower()
        mm = PRESS_TITLE_RE.search(title)
        if mm and mm.group(1) in NOM_MONTHS:
            period = f"{mm.group(2)}-{NOM_MONTHS.index(mm.group(1)) + 1:02d}"
            if best is None or period > best[1]:
                best = (MINFIN + href, period)
    return best


def read_press_release(url):
    """{'rev', 'og', 'nog', 'exp', 'bal'} → млрд руб. накоплено с начала года — таблица в пресс-релизе Минфина
    (та же «Предварительная оценка…»), доступна раньше официального xlsx."""
    html_ = _fetch_text(url)
    i, j = html_.find("<table"), html_.find("</table>")
    if i < 0 or j < 0:
        raise ValueError("в пресс-релизе не нашлась таблица")
    cum = {}
    for row in re.findall(r"<tr.*?</tr>", html_[i:j], re.S):
        cells = re.findall(r"<td.*?</td>", row, re.S)
        if len(cells) < 2:
            continue
        label = re.sub(r"&nbsp;", " ", re.sub(r"<[^>]+>", " ", cells[0]))
        label = re.sub(r"\s+", " ", label).strip().lower()
        val_txt = re.sub(r"&nbsp;", "", re.sub(r"<[^>]+>", " ", cells[1]))
        vm = re.search(r"[-−]?\d[\d\s]*(?:[.,]\d+)?", val_txt)
        val = float(vm.group(0).replace(" ", "").replace("−", "-").replace(",", ".")) if vm else None
        if val is None:
            continue
        if label == "доходы":
            cum.setdefault("rev", val)
        elif "ненефтегазовые доходы" in label:
            cum.setdefault("nog", val)
        elif "нефтегазовые доходы" in label and "базовые" not in label:
            cum.setdefault("og", val)
        elif label.startswith("расходы"):
            cum.setdefault("exp", val)
        elif label.startswith("дефицит"):
            cum.setdefault("bal", val)
    miss = [k for k in ("rev", "og", "nog", "exp", "bal") if k not in cum]
    if miss:
        raise ValueError(f"в таблице пресс-релиза не нашлись {miss}")
    return cum


def extend_press(book, press):
    """Продлить федеральный бюджет месяцем из пресс-релиза Минфина (доходы/ненефтегазовые доходы/расходы/дефицит) —
    только если он новее последнего полностью отчитанного месяца и идёт сразу за концом ряда (пропуск месяца — не
    продлеваем вслепую). НГД (og) из пресс-релиза не берём — extend_og даёт её точнее и обычно раньше. Если месяц уже
    добавлен extend_og — дополняет его недостающие поля; иначе добавляет сам. Возвращает месяц или None."""
    ms, cum = book["months"], book["cum"]
    m = press["month"]
    if m <= book["last_full"]:
        return None
    if m not in ms:
        if m != shift(ms[-1], 1):
            return None
        ms.append(m)
        for k in cum:
            cum[k].append(None)
    i = ms.index(m)
    for k in ("rev", "nog", "exp", "bal"):
        cum[k][i] = press["cum"][k]
    return m


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(" ", "").replace(",", ".")) if v not in (None, "") and str(v).strip() else None
    except ValueError:
        return None


def r1(v):
    return None if v is None else round(v, 1)


def add(*xs):
    """Сумма; None, если нет первого слагаемого (остальные None считаются нулём — например, НДФЛ до 2021 г.)."""
    if xs[0] is None:
        return None
    return sum(x or 0.0 for x in xs)


# ---------------- ВВП ----------------

def gdp_quarters():
    """[(год, квартал, млрд руб.)] — Росстат, лист «2»: строки годов, кварталов, значений."""
    import openpyxl
    rows = [list(r) for r in openpyxl.load_workbook(GDP_RAW, data_only=True, read_only=True)["2"].iter_rows(values_only=True)]
    yi = next(i for i, r in enumerate(rows) if any(isinstance(c, int) and 2000 < c < 2100 for c in r))
    years, qs, vals = rows[yi], rows[yi + 1], rows[yi + 2]
    out, y = [], None
    for yy, qq, v in zip(years, qs, vals):
        m = re.match(r"(\d{4})", str(yy)) if yy is not None else None
        y = int(m.group(1)) if m else y
        if y and qq and num(v) is not None:
            out.append((y, ["I", "II", "III", "IV"].index(str(qq).split()[0]) + 1, num(v)))
    return out


# ---------------- предпосылки: нефть, курс, рост ВВП ----------------

def urals_monthly():
    """{'2026-10': $/барр.} — Urals для налогообложения: лист «Месячные» книги НГД, пусто — среднее листа «Нефть_дневная»
    (как в ngd_model.py)."""
    import openpyxl
    from collections import defaultdict
    wb = openpyxl.load_workbook(NGD_INPUTS, data_only=True, read_only=True)
    out = {}
    for r in list(wb["Месячные"].iter_rows(values_only=True))[1:]:
        if isinstance(r[0], (dt.date, dt.datetime)) and num(r[1]) is not None:
            out[f"{r[0].year}-{r[0].month:02d}"] = num(r[1])
    daily = defaultdict(list)
    for r in list(wb["Нефть_дневная"].iter_rows(values_only=True))[1:]:
        if isinstance(r[0], (dt.date, dt.datetime)) and num(r[1]) is not None:
            daily[f"{r[0].year}-{r[0].month:02d}"].append(num(r[1]))
    for m, v in daily.items():
        out.setdefault(m, sum(v) / len(v))
    return out


def usd_monthly():
    """{'2026-11': руб.} — средний курс ЦБ за месяц, факт (data/ruble_fx.json, до last_fact)."""
    d = json.load(open(os.path.join(SITE, "data", "ruble_fx.json"), encoding="utf-8"))
    return {x[:7]: v for x, v in zip(d["dates"], d["usd"]) if x <= d["last_fact"] and v is not None}


def gdp_real_quarters():
    """[(год, квартал, млрд руб. в ценах 2021 г.)] — Росстат, лист «9»."""
    import openpyxl
    rows = [list(r) for r in openpyxl.load_workbook(GDP_RAW, data_only=True, read_only=True)["9"].iter_rows(values_only=True)]
    yi = next(i for i, r in enumerate(rows) if any(isinstance(c, int) and 2000 < c < 2100 for c in r))
    out, y = [], None
    for yy, qq, v in zip(rows[yi], rows[yi + 1], rows[yi + 2]):
        m = re.match(r"(\d{4})", str(yy)) if yy is not None else None
        y = int(m.group(1)) if m else y
        if y and qq and num(v) is not None:
            out.append((y, ["I", "II", "III", "IV"].index(str(qq).split()[0]) + 1, num(v)))
    return out


def assumptions(cols, plans, gdp_year, gdp_ltm):
    """Строки «Предпосылки» под таблицей ФБ: факт — среднее за год, столбец LTM — за те же 12 месяцев, что и бюджет
    (рост ВВП и номинальный ВВП — последние 4 квартала Росстата), план — ОНБНТП. gdp_ltm — (млрд руб., подпись) или None."""
    pa = plans.get("assumptions", {})
    rows = []

    def avg_rows(key, label, monthly, src):
        vals, notes = {}, {}
        for c in cols:
            if c["kind"] == "fact":
                ms = [m for m in monthly if m[:4] == c["key"]]
                vals[c["key"]] = round(sum(monthly[m] for m in ms) / 12, 1) if len(ms) == 12 else None
            elif c["kind"] == "ltm":
                ms = [shift(c["month"], -k) for k in range(11, -1, -1)]
                ok = all(m in monthly for m in ms)
                vals[c["key"]] = round(sum(monthly[m] for m in ms) / 12, 1) if ok else None
                if ok:
                    notes[c["key"]] = ltm_label(c["month"])
            else:
                vals[c["key"]] = pa.get(key, {}).get(c["key"])
        rows.append({"key": key, "label": label, "values": vals, "notes": notes, "source": src})

    try:
        avg_rows("urals", "Цена нефти Urals, $/барр.", urals_monthly(), "Минэкономразвития (для налогообложения)")
    except Exception as e:
        log(f"⚠ Urals: {e}")
    try:
        avg_rows("usd", "Курс доллара, ₽ (среднее за год)", usd_monthly(), "Банк России")
    except Exception as e:
        log(f"⚠ курс: {e}")
    try:
        rq = gdp_real_quarters()
        by = {}
        for y, q, v in rq:
            by.setdefault(y, {})[q] = v
        vals, notes = {}, {}
        for c in cols:
            if c["kind"] == "fact":
                y = int(c["key"])
                cur, prev = by.get(y, {}), by.get(y - 1, {})
                ok = all(q in cur and q in prev for q in (1, 2, 3, 4))
                vals[c["key"]] = round((sum(cur.values()) / sum(prev.values()) - 1) * 100, 1) if ok else None
            elif c["kind"] == "ltm":
                last4, prev4 = rq[-4:], rq[-8:-4]
                ok = len(prev4) == 4 and all((a[0] - 1, a[1]) == b[:2] for a, b in zip(last4, prev4))
                vals[c["key"]] = round((sum(x[2] for x in last4) / sum(x[2] for x in prev4) - 1) * 100, 1) if ok else None
                if ok:
                    notes[c["key"]] = q_window(last4[0], last4[-1])
            else:
                vals[c["key"]] = pa.get("gdp_growth", {}).get(c["key"])
        rows.append({"key": "gdp_growth", "label": "Рост ВВП, % г/г", "values": vals, "notes": notes, "source": "Росстат"})
    except Exception as e:
        log(f"⚠ рост ВВП: {e}")
    nom, nom_notes = {}, {}
    for c in cols:
        if c["kind"] == "ltm":
            nom[c["key"]] = round(gdp_ltm[0] / 1000, 1) if gdp_ltm else None
            if gdp_ltm:
                nom_notes[c["key"]] = gdp_ltm[1]
        else:
            nom[c["key"]] = round(gdp_year[c["key"]] / 1000, 1) if gdp_year.get(c["key"]) else None
    rows.append({"key": "gdp_nom", "label": "Номинальный ВВП, трлн ₽", "values": nom, "notes": nom_notes, "source": "Росстат"})
    return rows


def q_window(a, b):
    """(год, кв.) — (год, кв.) → «III кв.25–II кв.26»."""
    r = ["I", "II", "III", "IV"]
    return f"{r[a[1] - 1]} кв.{str(a[0])[2:]}–{r[b[1] - 1]} кв.{str(b[0])[2:]}"


# ---------------- ЧТОГУ: «Обзор банковской системы» ЦБ (файл проекта «Кредит») ----------------

CHTOGU_ROW = "Чистые требования к органам государственного управления"


def chtogu(gdp4m):
    """ЧТОГУ банковской системы: остаток на конец месяца и операции за месяц (без переоценки), млрд руб.
    В survey.xlsx остаток — на 1-е число (→ конец прошлого месяца), операции — за месяц заголовка."""
    import openpyxl
    path = os.path.join(CREDIT_RAW, "survey.xlsx")
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)

    def row(sheet, stock):
        rows = list(wb[sheet].iter_rows(values_only=True))
        hdr = rows[0]
        r = next(x for x in rows if str(x[0] or "").strip() == CHTOGU_ROW)
        out = {}
        for h, v in zip(hdr[1:], r[1:]):
            if isinstance(h, (dt.date, dt.datetime)):
                m = f"{h.year}-{h.month:02d}"
            else:
                mm = re.match(r"([а-я]{3})\.?(\d{2})", str(h or "").strip().lower())
                if not mm or mm.group(1) not in MON:
                    continue
                m = f"20{mm.group(2)}-{MON[mm.group(1)]:02d}"
            if num(v) is not None:
                out[shift(m, -1) if stock else m] = num(v) / 1000
        return out

    st, ops = row("Агрегированная форма обзора", True), row("Операции", False)
    months = sorted(m for m in set(st) | set(ops) if m >= "2011-01")
    o = [ops.get(m) for m in months]
    o12, o12p = [], []
    for i, m in enumerate(months):
        win = o[i - 11:i + 1] if i >= 11 else []
        v = sum(win) if len(win) == 12 and all(x is not None for x in win) and months[i - 11] == shift(m, -11) else None
        g = gdp4m(m)
        o12.append(r1(v))
        o12p.append(None if v is None or not g else round(v / g * 100, 2))
    return {"months": months, "stock": [r1(st.get(m)) for m in months], "ops": [r1(x) for x in o],
            "ops12": o12, "ops12_pct_gdp": o12p,
            "stock_pct_gdp": [None if st.get(m) is None or not gdp4m(m) else round(st[m] / gdp4m(m) * 100, 2) for m in months],
            "last_stock": max(st), "last_ops": max(ops)}


# ---------------- сборка ----------------

def derive(book, kind):
    """Производные ряды (накоплено с начала года) по тем же месяцам."""
    c = book["cum"]
    n = len(book["months"])
    g = lambda k: c.get(k, [None] * n)
    if kind == "fed":
        c["vat"] = [add(a, b) for a, b in zip(g("vat_dom"), g("vat_imp"))]
        c["turnover"] = [add(a, b, d, e, f) for a, b, d, e, f in
                         zip(g("vat_dom"), g("exc_dom"), g("vat_imp"), g("exc_imp"), g("duties"))]
        c["income"] = [add(a, b) for a, b in zip(g("profit"), g("ndfl"))]
        c["exc"] = [add(a, b) for a, b in zip(g("exc_dom"), g("exc_imp"))]
        known = [g(k) for k in ("vat_dom", "vat_imp", "profit", "exc_dom", "exc_imp", "duties")]
    else:
        known = [g(k) for k in ("vat", "profit", "ndfl", "ins", "exc", "duties")]
    c["rest_nog"] = [None if t is None or any(x is None for x in xs) else t - sum(xs)
                     for t, *xs in zip(g("nog"), *known)]


def monthly(book):
    """Помесячные значения из накопленных: январь — сам итог, дальше разница с прошлым месяцем того же года."""
    ms, out = book["months"], {}
    for k, s in book["cum"].items():
        v = []
        for i, x in enumerate(s):
            if x is None:
                v.append(None)
            elif ms[i].endswith("-01"):
                v.append(x)
            else:
                prev = s[i - 1] if i and ms[i - 1][:4] == ms[i][:4] and ms[i - 1] == shift(ms[i], -1) else None
                v.append(None if prev is None else x - prev)
        out[k] = v
    return out


def shift(m, k):
    y, mm = int(m[:4]), int(m[5:]) + k
    while mm < 1:
        y, mm = y - 1, mm + 12
    while mm > 12:
        y, mm = y + 1, mm - 12
    return f"{y}-{mm:02d}"


def rolling12(months, mon, gdp4m, keys):
    """Суммы за 12 мес. (млрд) и они же в % ВВП за 4 квартала (после последнего квартала Росстата — последняя сумма)."""
    out = {}
    for k in keys:
        s = mon.get(k)
        if not s:
            continue
        sums, pct = [], []
        for i in range(len(months)):
            win = s[i - 11:i + 1] if i >= 11 else []
            ok = len(win) == 12 and all(x is not None for x in win) and months[i - 11] == shift(months[i], -11)
            v = sum(win) if ok else None
            g = gdp4m(months[i])
            sums.append(r1(v))
            pct.append(None if v is None or not g else round(v / g * 100, 2))
        out[k] = {"sum": sums, "pct_gdp": pct}
    return out


def build():
    plans = json.load(open(PLANS, encoding="utf-8"))
    fb = read_month_book(os.path.join(BUDGET_DIR, "minfin_fb_month.xlsx"), FB_CODES)
    kb = read_month_book(os.path.join(BUDGET_DIR, "minfin_kb_month.xlsx"), KB_CODES)
    derive(fb, "fed")
    derive(kb, "con")
    fb["last_full"], kb["last_full"] = fb["months"][-1], kb["months"][-1]
    ngd_path = os.path.join(BUDGET_DIR, "minfin_ngd.xlsx")
    og_added = extend_og(fb, read_ngd_book(ngd_path)) if os.path.exists(ngd_path) else []
    press_url = None
    if os.path.exists(PRESS_FILE):
        try:
            press = json.load(open(PRESS_FILE, encoding="utf-8"))
            if extend_press(fb, press):
                press_url = press["url"]
        except Exception as e:
            log(f"⚠ пресс-релиз Минфина: {e}")

    gq = gdp_quarters()
    gdp_year = {}
    for y in sorted({q[0] for q in gq}):
        v = [q[2] for q in gq if q[0] == y]
        if len(v) == 4:
            gdp_year[str(y)] = sum(v)
    for y, v in plans["gdp_trln"].items():
        gdp_year.setdefault(y, v * 1000)
    s4 = {}
    for i in range(3, len(gq)):
        s4[(gq[i][0], gq[i][1])] = sum(x[2] for x in gq[i - 3:i + 1])
    last_q = (gq[-1][0], gq[-1][1])
    gdp_ltm = (sum(x[2] for x in gq[-4:]), q_window(gq[-4], gq[-1])) if len(gq) >= 4 else None

    def gdp4m(m):
        y, q = int(m[:4]), (int(m[5:]) - 1) // 3 + 1
        return s4.get((y, q)) or (s4.get(last_q) if (y, q) > last_q else None)

    est_years = set(plans.get("estimate_years", []))
    plan_years = sorted({y for sec in ("federal", "consolidated") for s in plans[sec].values() for y in s})

    def section(book, kind):
        ms, cum = book["months"], book["cum"]
        mon = monthly(book)
        last = book["last_full"]          # последний месяц полного исполнения (дальше — только НГД, см. extend_og)
        li = ms.index(last)
        # годовой факт — декабрь каждого полного года
        years = sorted({m[:4] for m in ms if m.endswith("-12")})
        annual = {k: {y: r1(s[ms.index(f"{y}-12")]) for y in years} for k, s in cum.items()}
        # план: федеральный — как в файле; консолидированный: НГД = НГД федерального (весь НГД — в федеральном бюджете)
        pl = {k: dict(v) for k, v in plans["federal" if kind == "fed" else "consolidated"].items()}
        if kind == "con":
            pl["og"] = dict(plans["federal"]["og"])
            pl["nog"] = {y: r - pl["og"][y] for y, r in pl["rev"].items() if y in pl["og"]}
        # годовой ряд для графиков: факт 2011…, затем оценка/план (год, которого нет в факте)
        ann_years = years + [y for y in plan_years if y not in years]
        kinds = ["fact" if y in years else ("estimate" if y in est_years else "plan") for y in ann_years]
        ann = {"years": ann_years, "kind": kinds, "gdp": [r1(gdp_year.get(y)) for y in ann_years], "series": {}}
        for k in sorted(set(annual) | set(pl)):
            vals = [annual.get(k, {}).get(y) if y in years else r1(pl.get(k, {}).get(y)) for y in ann_years]
            ann["series"][k] = {"value": vals,
                                "pct_gdp": [None if v is None or not gdp_year.get(y) else round(v / gdp_year[y] * 100, 2)
                                            for v, y in zip(vals, ann_years)]}
        # таблица: 2019…последний полный год — факт; затем LTM (12 месяцев по последний месяц исполнения), оценка, план
        cols = [{"key": y, "label": y, "kind": "fact"} for y in years if y >= "2019"]
        if not last.endswith("-12"):
            cols.append({"key": "ltm", "label": f"LTM {ltm_label(last)}", "kind": "ltm", "month": last,
                         "prelim": book["prelim"] == last})
        cols += [{"key": y, "label": f"{y} {'оценка' if y in est_years else 'план'}",
                  "kind": "estimate" if y in est_years else "plan"} for y in plan_years if y not in years]
        def ltm_at(key, i):
            s = mon.get(key)
            if not s or i < 11 or ms[i - 11] != shift(ms[i], -11) or any(x is None for x in s[i - 11:i + 1]):
                return None
            return sum(s[i - 11:i + 1])

        prev_i = ms.index(shift(last, -12)) if shift(last, -12) in ms else None
        rows_def = TABLE_ROWS[kind]
        rows = []
        for key, label, level in rows_def:
            vals, pct = {}, {}
            for c in cols:
                if c["kind"] == "fact":
                    v = annual.get(key, {}).get(c["key"])
                elif c["kind"] == "ltm":
                    v = r1(ltm_at(key, li))
                else:
                    v = r1(pl.get(key, {}).get(c["key"]))
                vals[c["key"]] = v
                g = gdp4m(last) if c["kind"] == "ltm" else gdp_year.get(c["key"])
                pct[c["key"]] = None if v is None or not g else round(v / g * 100, 2)
            yoy = prev = None  # к тем же 12 месяцам год назад: доходы/расходы — г/г, %; сальдо — прошлогоднее значение
            if prev_i is not None and not last.endswith("-12"):
                a, b = ltm_at(key, li), ltm_at(key, prev_i)
                prev = r1(b)
                if a is not None and b and key not in ("bal", "nog_bal"):
                    yoy = round((a / b - 1) * 100, 1)
            row = {"key": key, "label": label, "level": level, "values": vals, "pct_gdp": pct,
                   "ltm_yoy": yoy, "ltm_prev": prev}
            # НГД (og) и доходы/расходы/дефицит (из пресс-релиза Минфина, extend_press) известны дальше последнего
            # полностью отчитанного месяца — LTM по последний месяц, где есть данные именно по этому ряду
            lo = max((i for i, m in enumerate(ms) if cum.get(key) and cum[key][i] is not None), default=li)
            if lo > li and ltm_at(key, lo) is not None:
                j = ms.index(shift(ms[lo], -12)) if shift(ms[lo], -12) in ms else None
                a, b = ltm_at(key, lo), (ltm_at(key, j) if j is not None else None)
                note = ("НГД из сведений Минфина о нефтегазовых доходах" if key == "og" else
                        "предварительная оценка Минфина (пресс-релиз), официальный файл ещё не вышел")
                row["ltm_ext"] = {"label": f"LTM {ltm_label(ms[lo])}", "month": ms[lo], "value": r1(a),
                                  "yoy": round((a / b - 1) * 100, 1) if b and key not in ("bal", "nog_bal") else None,
                                  "note": note}
            rows.append(row)
        # структурный первичный дефицит — только данные Минфина (ОНБНТП): факт прошлых лет, оценка, план; LTM нет
        sp = plans.get("struct_primary_bal") if kind == "fed" else None
        if sp:
            rows.append({"key": "struct_bal", "label": "Структурный первичный дефицит (Минфин)", "level": 1,
                         "values": {c["key"]: (None if c["kind"] == "ltm" else r1(sp["value"].get(c["key"]))) for c in cols},
                         "pct_gdp": {c["key"]: (None if c["kind"] == "ltm" else sp["pct_gdp"].get(c["key"])) for c in cols},
                         "ltm_yoy": None, "ltm_prev": None})
        return {
            "months": ms, "last_month": last, "prelim_month": book["prelim"],
            "og_last_month": max((m for m, v in zip(ms, cum["og"]) if v is not None), default=last),
            "press_last_month": max((m for m, v in zip(ms, cum["rev"]) if v is not None), default=last),
            "cum": {k: [r1(x) for x in v] for k, v in cum.items()},
            "monthly": {k: [r1(x) for x in v] for k, v in mon.items()},
            "roll12": rolling12(ms, mon, gdp4m, ["rev", "og", "nog", "exp", "bal", "nog_bal", "vat", "vat_dom", "vat_imp",
                                                 "profit", "exc", "duties", "ins", "ndfl", "rest_nog"]),
            "annual": ann,
            "table": {"columns": cols, "rows": rows,
                      "assumptions": assumptions(cols, plans, gdp_year, gdp_ltm) if kind == "fed" else []},
        }

    fed, con = section(fb, "fed"), section(kb, "con")
    try:
        cg = chtogu(gdp4m)
    except Exception as e:
        log(f"⚠ ЧТОГУ: {e}")
        cg = None
    last = max(fed["last_month"], con["last_month"])
    y, m = int(last[:4]), int(last[5:])
    as_of = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
    out = {
        "data_as_of": as_of,
        "federal": fed,
        "consolidated": con,
        "chtogu": cg,
        "gdp_last_quarter": f"{last_q[0]}-Q{last_q[1]}",
        "sources": {
            "federal": MINFIN + FILES["minfin_fb_month.xlsx"][0],
            "consolidated": MINFIN + FILES["minfin_kb_month.xlsx"][0],
            "ngd": MINFIN + FILES["minfin_ngd.xlsx"][0],
            "budget_press": press_url or PRESS_LIST_URL,
            "plans": plans["source"], "plans_url": plans.get("source_url"),
            "chtogu": "https://www.cbr.ru/statistics/macro_itm/svs/",
            "gdp": "Росстат, номинальный ВВП по кварталам; на плановые годы — базовый прогноз Минфина (ОНБНТП)",
        },
    }
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else None
    if old == text:
        log(f"budget.json не изменился (данные по {as_of})")
        return
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, OUT)
    ngd_note = f", НГД — по {fed['og_last_month']}" if fed["og_last_month"] > fed["last_month"] else ""
    press_note = f", пресс-релиз — по {fed['press_last_month']}" if fed["press_last_month"] > fed["last_month"] else ""
    log(f"Обновлено: {OUT} — федеральный по {fed['last_month']}"
        f"{' (предв.)' if fed['prelim_month'] == fed['last_month'] else ''}"
        f"{ngd_note}{press_note}, консолидированный по {con['last_month']}")


def ltm_label(m):
    """'2026-10' → «ноя25–окт26» (12 месяцев по m)."""
    names = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
    a = shift(m, -11)
    return f"{names[int(a[5:]) - 1]}{a[2:4]}–{names[int(m[5:]) - 1]}{m[2:4]}"


def ytd_label(m):
    names = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
    k = int(m[5:])
    return "янв" if k == 1 else f"янв–{names[k - 1]}"


TABLE_ROWS = {
    "fed": [("rev", "Доходы", 0), ("og", "Нефтегазовые доходы", 1), ("nog", "Ненефтегазовые доходы", 1),
            ("turnover", "оборотные налоги (НДС, акцизы, пошлины)", 2), ("income", "налоги на доходы (прибыль, НДФЛ)", 2),
            ("exp", "Расходы", 0), ("bal", "Дефицит (−) / профицит (+)", 0), ("nog_bal", "Ненефтегазовый дефицит", 1)],
    "con": [("rev", "Доходы", 0), ("og", "Нефтегазовые доходы", 1), ("nog", "Ненефтегазовые доходы", 1),
            ("ins", "страховые взносы", 2), ("vat", "НДС", 2), ("ndfl", "НДФЛ", 2), ("profit", "налог на прибыль", 2),
            ("exp", "Расходы", 0), ("bal", "Дефицит (−) / профицит (+)", 0)],
}


# ---------------- Mac: забрать файлы Минфина ----------------

def curl(url, dest=None, timeout=120):
    """Системный curl (сертификат Минфина — российский УЦ; TLS-проверку не отключаем)."""
    cmd = ["curl", "-sfL", "-m", str(timeout), "--retry", "2", "-A", "Mozilla/5.0"] + (["-o", dest] if dest else []) + [url]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl {url}: код {r.returncode}")
    return r.stdout


def last_month(parsed):
    return parsed["months"][-1] + (" (предв.)" if parsed.get("prelim") else "") if "months" in parsed else max(parsed)


def fetch():
    os.makedirs(BUDGET_DIR, exist_ok=True)
    changed = 0
    for name, (page, rx) in FILES.items():
        try:
            html_ = curl(MINFIN + page).decode("utf-8", "ignore")
            m = re.search(rx, html_)
            if not m:
                raise RuntimeError(f"на странице {page} нет ссылки на файл")
            url = MINFIN + urllib.parse.quote(m.group(1), safe="/")
            fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=BUDGET_DIR)
            os.close(fd)
            curl(url, tmp)
            if name == "minfin_ngd.xlsx":
                reader = read_ngd_book
            else:
                codes = FB_CODES if name.startswith("minfin_fb") else KB_CODES
                reader = lambda path, c=codes: read_month_book(path, c)
            new = reader(tmp)                          # не книга / другая шапка — исключение, прежний файл остаётся
            dest = os.path.join(BUDGET_DIR, name)
            old = reader(dest) if os.path.exists(dest) else None
            if old == new:
                os.remove(tmp)
                log(f"{name}: без изменений (по {last_month(new)})")
            else:
                os.replace(tmp, dest)
                os.chmod(dest, 0o644)
                changed += 1
                log(f"{name}: обновлён — по {last_month(new)} ← {url}")
        except Exception as e:
            log(f"⛔ {name}: {e}")
            for f in os.listdir(BUDGET_DIR):
                if f.startswith("tmp") and f.endswith(".xlsx"):
                    os.remove(os.path.join(BUDGET_DIR, f))
    try:
        found = find_press_release()
        if found is None:
            log("minfin_fb_press: на первой странице пресс-центра релиза не нашлось")
        else:
            url, period = found
            cum = read_press_release(url)
            new = {"month": period, "cum": cum, "url": url}
            old = json.load(open(PRESS_FILE, encoding="utf-8")) if os.path.exists(PRESS_FILE) else None
            if old == new:
                log(f"minfin_fb_press: без изменений (по {period})")
            else:
                json.dump(new, open(PRESS_FILE, "w", encoding="utf-8"), ensure_ascii=False)
                changed += 1
                log(f"minfin_fb_press: обновлён — по {period} ← {url}")
    except Exception as e:
        log(f"⛔ minfin_fb_press: {e}")
    log(f"Файлов Минфина обновлено: {changed}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd == "build":
        build()
    else:
        sys.exit(__doc__)
