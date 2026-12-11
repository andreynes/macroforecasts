"""Входные книги «Рубля» и «НГД» между Mac и облачной машиной через бакет (02.12.2026).

Книги ведёт пользователь на Mac (RMM, ОРФР, «Данные по рублю», входные книги НГД, файл Минфина) или пишут Mac-скрипты
(данные модели экспортеров — collect_data.py, ОРФР — update_orfr.py). Считает и публикует вкладки облачная машина:

    python data_scripts/inputs_sync.py push      # Mac (launchd каждые 15 мин): изменившиеся книги → s3://…/inputs/
    python data_scripts/inputs_sync.py pull      # машина перед расчётом: inputs/ → свои папки; печатает «изменилось N»
    python data_scripts/inputs_sync.py status    # что где лежит (sha локально / в бакете)

Папки: NGD_DIR (НГД), RUB_DIR (Рубль; «Модель экспортеров» — внутри). По умолчанию — папки Mac.
Доступ к бакету — как у publish.py (Mac: ключ macro-publisher; машина: PUBLISH_AUTH=instance).
Книга, которую не удаётся открыть (сохраняется прямо сейчас), не отправляется — уйдёт в следующий раз.

Кто пишет файл (с 02.12.2026): книги пользователя — Mac; сводный ОРФР (update_orfr.py --auto), «Данные для модели
экспортеров» и raw/bonds (collect_data.py) — машина (site_jobs.sh exporters), считалка доли продаж (fx_sales_ratio.py) —
машина (site_jobs.sh ruble). Каждая сторона отправляет только свои
файлы и забирает только чужие: Mac (launchd) — push + pull, машина — pull перед расчётом, push после своих расчётов.
Сторона — по PUBLISH_AUTH (instance → машина) или INPUTS_SIDE=mac|vm.
"""
import glob
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish as P  # noqa: E402

NGD_DIR = os.environ.get("NGD_DIR") or "/Users/andrejkrylov/Desktop/Совкомбанк/НГД"
RUB_DIR = os.environ.get("RUB_DIR") or "/Users/andrejkrylov/Desktop/Совкомбанк/Рубль"
BUDGET_DIR = os.environ.get("BUDGET_DIR") or "/Users/andrejkrylov/Desktop/Совкомбанк/Бюджет"
PREFIX = "inputs"
STATE = os.path.expanduser(os.environ.get("INPUTS_STATE", "~/.config/macro/inputs_push_state.json"))

SIDE = os.environ.get("INPUTS_SIDE") or ("vm" if os.environ.get("PUBLISH_AUTH") == "instance" else "mac")

# (ключ в бакете без префикса, папка, путь внутри папки, кто пишет: mac | vm)
INPUTS = [
    ("ngd", NGD_DIR, "НГД_входные_данные.xlsx", "mac"),
    ("ngd", NGD_DIR, "НГД файл Минфина.xlsx", "mac"),
    ("ruble", RUB_DIR, "Russia Mega Model.xlsx", "mac"),
    ("ruble", RUB_DIR, "Данные по рублю.xlsx", "mac"),
    ("ruble", RUB_DIR, "Операции на валютном рынке (ОРФР, сводно).xlsx", "vm"),
    ("ruble", RUB_DIR, "Доля продаж валютной выручки (считалка).xlsx", "vm"),     # пишет fx_sales_ratio.py (задача ruble)
    ("ruble", RUB_DIR, "Модель экспортеров/Данные для модели экспортеров.xlsx", "vm"),
    # «Бюджет» (07.12.2026): исполнение федерального и консолидированного бюджетов — budget.py fetch на Mac (машине Минфин 503)
    ("budget", BUDGET_DIR, "minfin_fb_month.xlsx", "mac"),
    ("budget", BUDGET_DIR, "minfin_kb_month.xlsx", "mac"),
    ("budget", BUDGET_DIR, "minfin_ngd.xlsx", "mac"),
    # пресс-релиз «Предварительная оценка исполнения...» (11.12.2026): продлевает федеральный ряд на день-два раньше файла
    ("budget", BUDGET_DIR, "minfin_fb_press.json", "mac"),
]
# папки — одним архивом (1160 файлов облигаций по одному слались бы ~40 мин); архив побайтно стабилен: без времени и владельцев
DIRS = [("ruble", RUB_DIR, "Модель экспортеров/raw/bonds", "vm"),
        ("ngd", NGD_DIR, ".fnb_cache", "mac")]     # сообщения Минфина о ФНБ: машине minfin.gov.ru не отвечает


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def local_files(owner=None):
    """[(ключ в бакете, локальный путь)] — по маскам; owner — только файлы этой стороны."""
    out = []
    for grp, base, rel, own in INPUTS:
        if owner and own != owner:
            continue
        paths = sorted(glob.glob(os.path.join(base, rel))) if "*" in rel else [os.path.join(base, rel)]
        for p in paths:
            out.append((f"{PREFIX}/{grp}/{os.path.relpath(p, base)}", p))
    return out


def build_archive(base, rel, dest):
    """Детерминированный tar.gz папки: файлы по алфавиту, mtime/uid/gid = 0, gzip без времени."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        root = os.path.join(base, rel)
        for p in sorted(glob.glob(os.path.join(root, "**", "*"), recursive=True)):
            if not os.path.isfile(p):
                continue
            ti = tarfile.TarInfo(os.path.relpath(p, root))
            ti.size, ti.mtime, ti.mode = os.path.getsize(p), 0, 0o644
            with open(p, "rb") as f:
                tar.addfile(ti, f)
    with open(dest, "wb") as out, gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue())


def dir_key(grp, rel):
    return f"{PREFIX}/{grp}/{rel}.tar.gz"


def readable(path):
    if not path.endswith(".xlsx"):
        try:
            json.load(open(path, encoding="utf-8"))
            return True
        except Exception:  # noqa: BLE001
            return False
    try:
        import openpyxl
        openpyxl.load_workbook(path, read_only=True).close()
        return True
    except Exception:  # noqa: BLE001
        return False


def push():
    P.ensure_yc()
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        state = {}
    sent = 0
    for key, path in local_files(SIDE):
        if not os.path.isfile(path):
            print(f"  нет файла     {path}")
            continue
        d = md5(path)
        if state.get(key) == d:
            continue
        if not readable(path):
            print(f"  не открывается (сохраняется?) — позже: {os.path.basename(path)}")
            continue
        head = P.bucket_head(key)
        if not (head and head.get("etag", "").strip('"') == d):
            P.bucket_put(path, key)
            sent += 1
            print(f"  отправлен     {key}")
        state[key] = d
    with tempfile.TemporaryDirectory() as tmp:
        for grp, base, rel, own in DIRS:
            if own != SIDE or not os.path.isdir(os.path.join(base, rel)):
                continue
            key, arc = dir_key(grp, rel), os.path.join(tmp, "a.tar.gz")
            build_archive(base, rel, arc)
            d = md5(arc)
            if state.get(key) == d:
                continue
            head = P.bucket_head(key)
            if not (head and head.get("etag", "").strip('"') == d):
                P.bucket_put(arc, key)
                sent += 1
                print(f"  отправлен     {key}")
            state[key] = d
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    print(f"Отправлено книг: {sent}")


PULL_STATE = os.path.expanduser(os.environ.get("INPUTS_PULL_STATE", "~/.local/state/inputs_pull.json"))


def _safe_extract(arc, dest):
    with tarfile.open(arc, "r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile() or m.name.startswith("/") or ".." in m.name.split("/"):
                raise P.PublishError(f"подозрительный путь в архиве: {m.name}")
        tar.extractall(dest)


def pull():
    """Известные ключи по одному (head → ETag). ETag большого файла (RMM, многочастная загрузка) — не md5 содержимого:
    сверяем с ETag прошлой загрузки (PULL_STATE)."""
    P.ensure_yc()
    try:
        seen = json.load(open(PULL_STATE))
    except (OSError, ValueError):
        seen = {}
    items = [(f"{PREFIX}/{g}/{rel}", os.path.join(base, rel), False) for g, base, rel, own in INPUTS if own != SIDE]
    items += [(dir_key(g, rel), os.path.join(base, rel), True) for g, base, rel, own in DIRS if own != SIDE]
    changed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for key, path, is_dir in items:
            head = P.bucket_head(key)
            if not head:
                raise P.PublishError(f"нет в бакете: {key} (Mac ещё не отправил?)")
            etag = head.get("etag", "").strip('"')
            have = os.path.isdir(path) if is_dir else os.path.isfile(path)
            if have and (seen.get(key) == etag or (not is_dir and md5(path) == etag)):
                seen[key] = etag
                continue
            t = os.path.join(tmp, "f")
            if not P.bucket_get(key, t):
                raise P.PublishError(f"не скачался {key}")
            if is_dir:
                _safe_extract(t, path)
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.move(t, path)
            seen[key] = etag
            changed += 1
            print(f"  обновлён      {os.path.basename(path)}{' (папка)' if is_dir else ''}")
    os.makedirs(os.path.dirname(PULL_STATE), exist_ok=True)
    with open(PULL_STATE, "w") as f:
        json.dump(seen, f, ensure_ascii=False, indent=1)
    print(f"Входные книги из бакета: изменилось {changed}")


def status():
    P.ensure_yc()
    for grp, base, rel, own in DIRS:
        print(f"  {'есть' if P.bucket_head(dir_key(grp, rel)) else 'НЕТ '}  [{own}] {dir_key(grp, rel)} (архив папки)")
    own_of = {f"{PREFIX}/{g}/{rel}": own for g, base, rel, own in INPUTS}
    for key, path in local_files():
        head = P.bucket_head(key)
        rem = head.get("etag", "").strip('"') if head else "—"
        loc = md5(path) if os.path.isfile(path) else "—"
        print(f"  {'=' if loc == rem else '≠'}  [{own_of.get(key, '?')}] {key}")


if __name__ == "__main__":
    fn = {"push": push, "pull": pull, "status": status}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not fn:
        print(__doc__)
        sys.exit(2)
    try:
        fn()
    except P.PublishError as e:
        print(f"!!! ОШИБКА: {e}")
        sys.exit(1)
