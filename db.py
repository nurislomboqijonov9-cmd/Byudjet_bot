"""Ijara hisobi — ma'lumotlar bazasi (SQLite).

Mijoz = alohida shaxs (id, ism, telefon). Bir xil ismli mijozlar telefon bilan farqlanadi.
Hisob qoidasi: chiqgan kun HAM, qaytgan kun HAM hisoblanmaydi.
"""
import os
import sqlite3
from datetime import datetime, date
from pathlib import Path
try:
    from zoneinfo import ZoneInfo
    TASHKENT = ZoneInfo("Asia/Tashkent")
except Exception:
    TASHKENT = None

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).parent))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "arenda.db"

# Birinchi admin (ega) — bazada bo'lsa ham, bo'lmasa ham DOIM admin, o'chib ketmaydi.
OWNER_ID = int(os.getenv("OWNER_ID", "7589459697"))

# Qo'shimcha adminlar — muhit o'zgaruvchisidan: EXTRA_ADMINS="111,222" (vergul bilan Telegram ID).
# Ega (OWNER_ID) doim ro'yxatda. Kodda qattiq ID yo'q.
EXTRA_ADMINS = {OWNER_ID} | {int(x) for x in os.getenv("EXTRA_ADMINS", "").replace(" ", "").split(",") if x.isdigit()}


def now_tk():
    if TASHKENT:
        return datetime.now(TASHKENT).replace(tzinfo=None)
    return datetime.utcnow()


def today_tk():
    return now_tk().date()


def _con():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    con = _con()
    con.execute("""CREATE TABLE IF NOT EXISTS mijozlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ism TEXT NOT NULL, telefon TEXT, adres TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS partiyalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mijoz_id INTEGER NOT NULL,
        partiya_raqam INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, miqdor REAL NOT NULL, kunlik_narx REAL NOT NULL,
        chiqgan_sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS qaytarishlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, partiya_id INTEGER NOT NULL,
        miqdor REAL NOT NULL, qaytgan_sana TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS tolovlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        summa REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS qoshimcha (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        tur TEXT NOT NULL, summa REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS eslatmalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        vada_sana TEXT NOT NULL, izoh TEXT, yuborildi INTEGER DEFAULT 0, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT, sana TEXT, model TEXT,
        in_tok INTEGER DEFAULT 0, out_tok INTEGER DEFAULT 0)""")

    # Eski versiyalardan ko'chirish: agar 'mijoz' (matn) ustuni bo'lsa —
    # mijoz_id ni to'ldirib, eski majburiy 'mijoz' ustunini butunlay olib tashlaymiz.
    cols = [r[1] for r in con.execute("PRAGMA table_info(partiyalar)").fetchall()]
    if "mijoz" in cols:
        if "mijoz_id" not in cols:
            con.execute("ALTER TABLE partiyalar ADD COLUMN mijoz_id INTEGER")
        # Bo'sh mijoz_id larni to'ldirish (ism bo'yicha mavjud mijozga bog'lash yoki yaratish)
        miss = con.execute("SELECT id, mijoz FROM partiyalar WHERE mijoz_id IS NULL AND mijoz IS NOT NULL").fetchall()
        for rid, nm in miss:
            m = con.execute("SELECT id FROM mijozlar WHERE LOWER(TRIM(ism))=LOWER(TRIM(?)) LIMIT 1", (nm,)).fetchone()
            cid = m[0] if m else con.execute(
                "INSERT INTO mijozlar (ism, telefon, yaratilgan) VALUES (?, NULL, ?)",
                (nm, now_tk().isoformat())).lastrowid
            con.execute("UPDATE partiyalar SET mijoz_id = ? WHERE id = ?", (cid, rid))
        # Jadvalni yangi sxema bilan qayta qurish (eski 'mijoz' ustunisiz)
        con.execute("DROP TABLE IF EXISTS partiyalar_new")
        con.execute("""CREATE TABLE partiyalar_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
            partiya_raqam INTEGER NOT NULL, mahsulot TEXT NOT NULL, miqdor REAL NOT NULL,
            kunlik_narx REAL NOT NULL, chiqgan_sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")
        con.execute("""INSERT INTO partiyalar_new
            (id, mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan)
            SELECT id, mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan
            FROM partiyalar WHERE mijoz_id IS NOT NULL""")
        con.execute("DROP TABLE partiyalar")
        con.execute("ALTER TABLE partiyalar_new RENAME TO partiyalar")

    # Manzil ustuni (eski bazalarga ham qo'shiladi)
    mcols = [r[1] for r in con.execute("PRAGMA table_info(mijozlar)").fetchall()]
    if "adres" not in mcols:
        con.execute("ALTER TABLE mijozlar ADD COLUMN adres TEXT")
    if "status" not in mcols:
        con.execute("ALTER TABLE mijozlar ADD COLUMN status TEXT")

    # Xodimlar (botga kirish huquqi). rol: 'admin' yoki 'xodim'.
    con.execute("""CREATE TABLE IF NOT EXISTS xodimlar (
        id INTEGER PRIMARY KEY,
        ism TEXT, rol TEXT NOT NULL DEFAULT 'xodim',
        qoshgan_id INTEGER, yaratilgan TEXT NOT NULL)""")
    xcols = [r[1] for r in con.execute("PRAGMA table_info(xodimlar)").fetchall()]
    if "login" not in xcols:
        con.execute("ALTER TABLE xodimlar ADD COLUMN login TEXT")
    if "parol_hash" not in xcols:
        con.execute("ALTER TABLE xodimlar ADD COLUMN parol_hash TEXT")
    # Ega doim admin
    con.execute("INSERT OR IGNORE INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, ?, 'admin', ?, ?)",
                (OWNER_ID, "Ega", OWNER_ID, now_tk().isoformat()))
    con.execute("UPDATE xodimlar SET rol='admin' WHERE id=?", (OWNER_ID,))
    # Eski ALLOWED_USER_IDS ni bir marta ko'chirish (xodim sifatida) — mavjud xodimlar kirishdan chiqib qolmasin
    for tok in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(","):
        if tok.isdigit() and int(tok) != OWNER_ID:
            con.execute("INSERT OR IGNORE INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, NULL, 'xodim', ?, ?)",
                        (int(tok), OWNER_ID, now_tk().isoformat()))

    # Sozlamalar (masalan pul yig'ish chegarasi — necha kunlik ijara)
    con.execute("CREATE TABLE IF NOT EXISTS sozlamalar (kalit TEXT PRIMARY KEY, qiymat TEXT)")
    # Pul yig'ish eslatmasi oxirgi yuborilgan sana (har mijozga)
    mcols2 = [r[1] for r in con.execute("PRAGMA table_info(mijozlar)").fetchall()]
    if "yig_sana" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN yig_sana TEXT")
    if "qayd" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN qayd TEXT")
    if "tolov_turi" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN tolov_turi TEXT")
    if "predoplata" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN predoplata INTEGER DEFAULT 0")
    if "bolim" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN bolim TEXT")
        con.execute("UPDATE mijozlar SET bolim='ijara' WHERE bolim IS NULL OR bolim=''")
    if "token" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN token TEXT")
    if "lat" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN lat REAL")
    if "lon" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN lon REAL")
    # Havolasi yo'q mijozlarga token beramiz (bir marta, keyin o'zgarmaydi)
    import secrets as _sec
    for r in con.execute("SELECT id FROM mijozlar WHERE token IS NULL OR token=''").fetchall():
        con.execute("UPDATE mijozlar SET token=? WHERE id=?", (_sec.token_urlsafe(9), r[0]))

    # Zakazlar (2 qavatli model): mahsulot bo'yicha umumiy buyurtma. Chiqishlar (partiyalar) shunga bog'lanadi.
    con.execute("""CREATE TABLE IF NOT EXISTS zakazlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, jami_miqdor REAL NOT NULL DEFAULT 0, yaratilgan TEXT NOT NULL)""")
    pcols = [r[1] for r in con.execute("PRAGMA table_info(partiyalar)").fetchall()]
    if "zakaz_id" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN zakaz_id INTEGER")
    if "manzil" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN manzil TEXT")
    if "brov_kim" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN brov_kim TEXT")
    if "brov_miqdor" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN brov_miqdor REAL")
    if "birlik" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN birlik TEXT")
    # Eski partiyalarni zakazga bog'lash: har (mijoz, mahsulot) uchun bitta zakaz, jami = chiqqanlar yig'indisi
    orphans = con.execute(
        "SELECT DISTINCT mijoz_id, mahsulot FROM partiyalar WHERE zakaz_id IS NULL").fetchall()
    for mid, mah in orphans:
        z = con.execute("SELECT id FROM zakazlar WHERE mijoz_id=? AND LOWER(TRIM(mahsulot))=LOWER(TRIM(?)) LIMIT 1",
                        (mid, mah)).fetchone()
        if z:
            zid = z[0]
        else:
            summ = con.execute("SELECT COALESCE(SUM(miqdor),0) FROM partiyalar WHERE mijoz_id=? AND mahsulot=?",
                               (mid, mah)).fetchone()[0]
            zid = con.execute("INSERT INTO zakazlar (mijoz_id, mahsulot, jami_miqdor, yaratilgan) VALUES (?,?,?,?)",
                              (mid, mah, summ, now_tk().isoformat())).lastrowid
        con.execute("UPDATE partiyalar SET zakaz_id=? WHERE mijoz_id=? AND mahsulot=? AND zakaz_id IS NULL",
                    (zid, mid, mah))

    # ---------- Haydovchilar ----------
    con.execute("""CREATE TABLE IF NOT EXISTS haydovchilar (
        id INTEGER PRIMARY KEY, ism TEXT, telefon TEXT,
        faol INTEGER NOT NULL DEFAULT 1, yaratilgan TEXT NOT NULL)""")
    try:
        con.execute("ALTER TABLE haydovchilar ADD COLUMN kuzat_token TEXT")
    except Exception:
        pass
    con.execute("""CREATE TABLE IF NOT EXISTS gps_nuqta (
        id INTEGER PRIMARY KEY AUTOINCREMENT, hid INTEGER, lat REAL, lon REAL,
        vaqt TEXT, acc REAL)""")

    # ---------- Yetkazma vazifalari (haydovchi uchun) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS vazifalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT,
        mijoz_id INTEGER NOT NULL, tur TEXT NOT NULL DEFAULT 'yetkazish',
        manzil TEXT, lat REAL, lon REAL, izoh TEXT,
        haydovchi TEXT, holat TEXT NOT NULL DEFAULT 'yangi',
        sana TEXT, yaratilgan TEXT NOT NULL, bajarilgan TEXT,
        rasm TEXT, imzo TEXT, qabul_qildi TEXT)""")
    vcols = [r[1] for r in con.execute("PRAGMA table_info(vazifalar)").fetchall()]
    if "mijoz_nom" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN mijoz_nom TEXT")
    if "telefon" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN telefon TEXT")
    if "haydovchi_id" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN haydovchi_id INTEGER")
    con.execute("""CREATE TABLE IF NOT EXISTS vazifa_tovar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, vazifa_id INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, miqdor REAL NOT NULL,
        birlik TEXT, kunlik_narx REAL DEFAULT 0)""")

    # ---------- Brovdan (boshqadan olib turilgan) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS brovlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kim TEXT NOT NULL, mahsulot TEXT NOT NULL,
        miqdor REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS brov_qaytarish (
        id INTEGER PRIMARY KEY AUTOINCREMENT, brov_id INTEGER NOT NULL,
        miqdor REAL NOT NULL, sana TEXT NOT NULL)""")
    bcols = [r[1] for r in con.execute("PRAGMA table_info(brovlar)").fetchall()]
    if "mijoz_id" not in bcols:
        con.execute("ALTER TABLE brovlar ADD COLUMN mijoz_id INTEGER")
    if "kunlik_narx" not in bcols:
        con.execute("ALTER TABLE brovlar ADD COLUMN kunlik_narx REAL DEFAULT 0")
    # O'zimiz uchun qaydlar (eslatmasiz, shunchaki yozib qo'yish)
    con.execute("""CREATE TABLE IF NOT EXISTS qaydlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        matn TEXT NOT NULL, sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")

    # ---------- Ombor (ostatka) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS ombor_mahsulot (
        id TEXT PRIMARY KEY, name TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0, out_qty INTEGER NOT NULL DEFAULT 0,
        sort_order INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ombor_tarix (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mahsulot_id TEXT, mahsulot_nom TEXT,
        tur TEXT, miqdor INTEGER, ombor_after INTEGER, izoh TEXT, ts TEXT NOT NULL)""")
    try:
        con.execute("ALTER TABLE ombor_tarix ADD COLUMN izoh TEXT")
    except Exception:
        pass
    c = con.execute("SELECT COUNT(*) FROM ombor_mahsulot").fetchone()[0]
    if c == 0:
        seed = [
            ("Lyulka", 38, 28), ("Fasadni lesa (Yashil lesa)", 2626, 2235),
            ("Fasad krest (yashil)", 48, 0), ("Stoyka 1.2 m", 202, 0),
            ("Stoyka 1 m", 294, 0), ("Stoyka 4 m", 4087, 3928),
            ("Stoyka 4.5 m", 818, 816), ("Stoyka 5 m", 4280, 3964),
            ("Stoyka 5.5 m", 351, 290), ("Lesa 80", 130, 126),
            ("Qizil havoza", 32, 0), ("Monolit lesa 1.5 m", 600, 425),
            ("Monolit lesa 2 m", 2398, 2178), ("Soyedinitel", 6662, 3502),
            ("Rezba", 9023, 5651), ("Univilka", 5773, 4399),
            ("Tayrot 1 m", 2789, 1674), ("Tayrot 1.2 m", 466, 466),
            ("Taxta", 2839, 2597), ("Balka 3 m", 2712, 1698),
            ("Balka 3.3 m", 10, 0),
        ]
        for i, (nom, total, out) in enumerate(seed):
            pid = _ombor_slug(nom) + f"-{i}"
            con.execute("INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order) VALUES (?,?,?,?,?)",
                        (pid, nom, total, out, i))

    con.commit()
    con.close()


# ---------- Mijozlar ----------
def clean_phone(s):
    if not s:
        return None
    d = "".join(c for c in str(s) if c.isdigit())
    return d or None


def clean_phones(s):
    """Bir nechta raqamni ajratadi. Vergul, probel, tire — hammasi bo'ladi.
    Standart raqam uzunligi (9 yoki 12 xona) bo'yicha guruhlaydi, shunda
    '90 123 45 67' bitta raqam, '935053646 933979230' ikkita raqam bo'ladi."""
    if not s:
        return None
    import re
    tokens = [t for t in re.split(r"\D+", str(s)) if t]  # faqat raqam bo'laklari
    numbers = []
    cur = ""
    for tok in tokens:
        cur += tok
        if len(cur) == 9 or len(cur) >= 12:  # to'liq raqam yig'ildi
            numbers.append(cur)
            cur = ""
    if cur:
        numbers.append(cur)
    return ", ".join(numbers) or None


def phone_list(s):
    """Mijozning raqamlari ro'yxati (faqat raqamlar)."""
    if not s:
        return []
    import re
    return [d for p in re.split(r"[,;\n/]+", str(s)) if (d := "".join(c for c in p if c.isdigit()))]


def add_mijoz(ism, telefon=None, bolim="ijara", adres=None):
    bolim = "sotuv" if str(bolim or "").lower().startswith("sot") else "ijara"
    con = _con()
    import secrets as _sec
    cur = con.execute(
        "INSERT INTO mijozlar (ism, telefon, adres, yaratilgan, bolim, token) VALUES (?, ?, ?, ?, ?, ?)",
        (ism.strip(), clean_phones(telefon), (adres or "").strip() or None,
         now_tk().isoformat(), bolim, _sec.token_urlsafe(9)))
    con.commit()
    mid = cur.lastrowid
    con.close()
    return mid


def update_mijoz(mijoz_id, ism, telefon, adres=None):
    con = _con()
    if adres is None:
        con.execute("UPDATE mijozlar SET ism = ?, telefon = ? WHERE id = ?",
                    (ism.strip(), clean_phones(telefon), mijoz_id))
    else:
        con.execute("UPDATE mijozlar SET ism = ?, telefon = ?, adres = ? WHERE id = ?",
                    (ism.strip(), clean_phones(telefon), (adres or "").strip() or None, mijoz_id))
    con.commit()
    con.close()


def get_mijoz(mijoz_id):
    con = _con()
    r = con.execute("SELECT * FROM mijozlar WHERE id = ?", (mijoz_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def set_adres(mijoz_id, adres):
    con = _con()
    con.execute("UPDATE mijozlar SET adres = ? WHERE id = ?", ((adres or "").strip() or None, mijoz_id))
    con.commit()
    con.close()


def set_status(mijoz_id, status):
    if status not in ("faol", "nofaol", "sotuv", None):
        return
    con = _con()
    con.execute("UPDATE mijozlar SET status = ? WHERE id = ?", (status, mijoz_id))
    con.commit()
    con.close()


def mijozlar_by_name(ism):
    con = _con()
    rows = con.execute("SELECT * FROM mijozlar WHERE LOWER(TRIM(ism)) = LOWER(TRIM(?)) ORDER BY id",
                       (ism,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def all_customers():
    con = _con()
    rows = con.execute("SELECT id, ism, telefon FROM mijozlar ORDER BY id").fetchall()
    con.close()
    return [dict(r) for r in rows]


def similar_mijozlar(ism, threshold=0.8):
    """O'xshash mijozlarni topadi: imlo (Fathulla~Fatxulla), ism ichidagi so'z
    (Botir ~ 'Botir Lesachi') va qism (substring) bo'yicha."""
    from difflib import SequenceMatcher
    _HON = {"aka", "uka", "opa", "aya", "xon", "boy", "ota", "amaki", "amma", "jon"}

    def _nrm(s):
        s = (s or "").strip().lower()
        for ch in "'ʻ`’‘":
            s = s.replace(ch, "'")
        return " ".join(s.split())

    def _tok(s):
        return [w for w in _nrm(s).split() if len(w) >= 2 and w not in _HON]

    a = _nrm(ism)
    if not a:
        return []
    atoks = _tok(ism)
    a_first = atoks[0] if atoks else (a.split()[0] if a.split() else a)
    res = []
    for m in all_customers():
        b = _nrm(m["ism"])
        if not b or a == b:
            continue  # aniq mos kelganlar alohida ishlanadi
        btoks = _tok(m["ism"])
        b_first = btoks[0] if btoks else (b.split()[0] if b.split() else b)
        score = SequenceMatcher(None, a, b).ratio()
        # Qism (so'z chegarasida): "botir" <-> "botir lesachi"
        if len(a) >= 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} "):
            score = max(score, 0.95)
        # Birinchi ism mosligi
        if len(a_first) >= 3 and (a_first == b_first or a_first in btoks or b_first in atoks):
            score = max(score, 0.9)
        else:
            shared = set(atoks) & set(btoks)
            if shared and max(len(w) for w in shared) >= 4:
                score = max(score, 0.85)
        if score >= threshold:
            res.append((score, m))
    res.sort(key=lambda x: -x[0])
    return [m for _, m in res]


def delete_mijoz(mijoz_id):
    con = _con()
    ids = [r[0] for r in con.execute("SELECT id FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,)).fetchall()]
    for pid in ids:
        con.execute("DELETE FROM qaytarishlar WHERE partiya_id = ?", (pid,))
    con.execute("DELETE FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,))
    con.execute("DELETE FROM mijozlar WHERE id = ?", (mijoz_id,))
    con.commit()
    con.close()
    try:
        ombor_recalc()
    except Exception:
        pass


# ---------- Xodimlar / ruxsat ----------
def is_allowed(uid):
    """Botga kirish huquqi bormi (ega, admin yoki xodim)."""
    if uid in EXTRA_ADMINS:
        return True
    if uid in OLINGAN_XODIMLAR:
        return False
    if uid == OWNER_ID:
        return True
    con = _con()
    r = con.execute("SELECT 1 FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return r is not None


def is_admin(uid):
    if uid in EXTRA_ADMINS:
        return True
    if uid in OLINGAN_XODIMLAR:
        return False
    if uid == OWNER_ID:
        return True
    con = _con()
    r = con.execute("SELECT rol FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return bool(r) and r[0] == "admin"


def is_owner(uid):
    return uid == OWNER_ID


def get_xodim(uid):
    con = _con()
    r = con.execute("SELECT * FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return dict(r) if r else None


def add_xodim(uid, ism=None, rol="xodim", qoshgan_id=None):
    """Yangi xodim/admin qo'shadi yoki mavjudini yangilaydi (rol/ism)."""
    if rol not in ("xodim", "admin", "aloqa", "koruvchi", "perech", "lyulka"):
        rol = "xodim"
    con = _con()
    ex = con.execute("SELECT id FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    if ex:
        con.execute("UPDATE xodimlar SET ism = COALESCE(?, ism), rol = ? WHERE id = ?", (ism or None, rol, uid))
    else:
        con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, ?, ?, ?, ?)",
                    (uid, ism or None, rol, qoshgan_id, now_tk().isoformat()))
    con.commit()
    con.close()


def remove_xodim(uid):
    """Egani hech qachon o'chirmaydi."""
    if uid == OWNER_ID:
        return False
    con = _con()
    con.execute("DELETE FROM xodimlar WHERE id = ?", (uid,))
    con.commit()
    con.close()
    return True


def all_xodimlar():
    con = _con()
    rows = con.execute("SELECT * FROM xodimlar ORDER BY (rol='admin') DESC, id").fetchall()
    con.close()
    return [dict(r) for r in rows]


def xodim_ids():
    """Eslatma yuboriladigan hamma ID (ega ham albatta). Umumiy hisob chiqarib tashlanadi."""
    con = _con()
    ids = [r[0] for r in con.execute("SELECT id FROM xodimlar WHERE id > 100000").fetchall()]
    con.close()
    if OWNER_ID not in ids:
        ids.append(OWNER_ID)
    return ids


# ---------- Partiyalar ----------
def find_or_create_zakaz(mijoz_id, mahsulot, con=None):
    """(mijoz, mahsulot) uchun mavjud zakazni topadi yoki yangi ochadi. zakaz_id qaytaradi."""
    own = con is None
    if own:
        con = _con()
    z = con.execute("SELECT id FROM zakazlar WHERE mijoz_id=? AND LOWER(TRIM(mahsulot))=LOWER(TRIM(?)) LIMIT 1",
                    (mijoz_id, mahsulot)).fetchone()
    if z:
        zid = z[0]
    else:
        zid = con.execute("INSERT INTO zakazlar (mijoz_id, mahsulot, jami_miqdor, yaratilgan) VALUES (?,?,0,?)",
                          (mijoz_id, mahsulot, now_tk().isoformat())).lastrowid
    if own:
        con.commit()
        con.close()
    return zid


def set_zakaz_total(zakaz_id, jami_miqdor):
    con = _con()
    con.execute("UPDATE zakazlar SET jami_miqdor=? WHERE id=?", (float(jami_miqdor or 0), zakaz_id))
    con.commit()
    con.close()


def get_zakaz(zakaz_id):
    con = _con()
    r = con.execute("SELECT * FROM zakazlar WHERE id=?", (zakaz_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def delete_zakaz(zakaz_id):
    """Zakaz va uning barcha chiqishlari (partiyalari) hamda qaytarishlarini o'chiradi."""
    con = _con()
    pids = [r[0] for r in con.execute("SELECT id FROM partiyalar WHERE zakaz_id=?", (zakaz_id,)).fetchall()]
    for pid in pids:
        con.execute("DELETE FROM qaytarishlar WHERE partiya_id=?", (pid,))
    con.execute("DELETE FROM partiyalar WHERE zakaz_id=?", (zakaz_id,))
    con.execute("DELETE FROM zakazlar WHERE id=?", (zakaz_id,))
    con.commit()
    con.close()


def next_raqam(mijoz_id):
    con = _con()
    r = con.execute("SELECT MAX(partiya_raqam) FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,)).fetchone()
    con.close()
    return (r[0] or 0) + 1


def add_partiya(mijoz_id, mahsulot, miqdor, kunlik_narx, chiqgan_sana, zakaz_id=None, manzil=None,
                brov_kim=None, brov_miqdor=None, birlik=None):
    raqam = next_raqam(mijoz_id)
    brov_kim = (brov_kim or "").strip() or None
    if brov_kim and not brov_miqdor:
        brov_miqdor = miqdor          # soni aytilmasa — hammasi o'shandan
    if not brov_kim:
        brov_miqdor = None
    con = _con()
    # Bo'sh joy/registr farqi bilan shu nom allaqachon bo'lsa — o'sha mavjud yozuvga birlashtiramiz
    # (masalan "Balka 3m" -> mavjud "Balka 3 m"). Qavslar farqi saqlanadi.
    try:
        _k = "".join((mahsulot or "").lower().split())
        if _k:
            for _r in con.execute("SELECT mahsulot, COUNT(*) c FROM partiyalar GROUP BY mahsulot ORDER BY c DESC").fetchall():
                if "".join((_r["mahsulot"] or "").lower().split()) == _k:
                    mahsulot = _r["mahsulot"]
                    break
    except Exception:
        pass
    if zakaz_id is None:
        zakaz_id = find_or_create_zakaz(mijoz_id, mahsulot, con)
    cur = con.execute(
        """INSERT INTO partiyalar (mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan, zakaz_id, manzil, brov_kim, brov_miqdor, birlik)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (mijoz_id, raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, now_tk().isoformat(), zakaz_id,
         (manzil or None), brov_kim, brov_miqdor, (birlik or None)),
    )
    con.commit()
    pid = cur.lastrowid
    con.close()
    # Eski sanali chiqish qo'shilgan bo'lsa ham — qaytarishlarni sana bo'yicha
    # qayta taqsimlaymiz (hisob uzluksiz bo'lishi uchun)
    try:
        _fifo_qaytarish_tuzat(mijoz_id, mahsulot)
    except Exception:
        pass
    return pid, raqam


def get_partiya(mijoz_id, raqam):
    con = _con()
    r = con.execute("SELECT * FROM partiyalar WHERE mijoz_id = ? AND partiya_raqam = ?", (mijoz_id, raqam)).fetchone()
    con.close()
    return dict(r) if r else None


def get_partiya_by_id(partiya_id):
    con = _con()
    r = con.execute("SELECT * FROM partiyalar WHERE id = ?", (partiya_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def update_partiya(partiya_id, mahsulot, miqdor, kunlik_narx, chiqgan_sana, manzil=None,
                   brov_kim=None, brov_miqdor=None):
    brov_kim = (brov_kim or "").strip() or None
    if brov_kim and not brov_miqdor:
        brov_miqdor = miqdor
    if not brov_kim:
        brov_miqdor = None
    con = _con()
    con.execute(
        "UPDATE partiyalar SET mahsulot=?, miqdor=?, kunlik_narx=?, chiqgan_sana=?, manzil=?, brov_kim=?, brov_miqdor=? WHERE id=?",
        (mahsulot, miqdor, kunlik_narx, str(chiqgan_sana)[:10], (manzil or None), brov_kim, brov_miqdor, partiya_id),
    )
    con.commit()
    con.close()
    # Sana/son o'zgardi -> qaytarishlarni sana bo'yicha qayta taqsimlaymiz
    try:
        _p = get_partiya_by_id(partiya_id)
        if _p:
            _fifo_qaytarish_tuzat(_p["mijoz_id"], _p["mahsulot"])
    except Exception:
        pass


def partiyalar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM partiyalar WHERE mijoz_id = ? ORDER BY partiya_raqam", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def zakazlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM zakazlar WHERE mijoz_id = ? ORDER BY id", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def delete_partiya(partiya_id):
    con = _con()
    _row = con.execute("SELECT mijoz_id, mahsulot FROM partiyalar WHERE id=?", (partiya_id,)).fetchone()
    _mid = _row["mijoz_id"] if _row else None
    _mah = _row["mahsulot"] if _row else None
    con.execute("DELETE FROM qaytarishlar WHERE partiya_id = ?", (partiya_id,))
    con.execute("DELETE FROM partiyalar WHERE id = ?", (partiya_id,))
    con.commit()
    con.close()
    # Partiya o'chdi -> qolgan partiyalar uchun qaytarishlarni qayta taqsimlaymiz
    if _mid and _mah:
        try:
            _fifo_qaytarish_tuzat(_mid, _mah)
        except Exception:
            pass
    # Mahsulot o'chdi -> ombordagi 'ijarada' sonini qayta hisoblaymiz (omborga qaytadi)
    try:
        ombor_recalc()
    except Exception:
        pass


# ---------- Qaytarishlar ----------
def add_return(partiya_id, miqdor, qaytgan_sana):
    con = _con()
    cur = con.execute("INSERT INTO qaytarishlar (partiya_id, miqdor, qaytgan_sana) VALUES (?, ?, ?)",
                      (partiya_id, miqdor, qaytgan_sana))
    con.commit()
    rid = cur.lastrowid
    con.close()
    return rid


def delete_return(return_id):
    con = _con()
    con.execute("DELETE FROM qaytarishlar WHERE id = ?", (return_id,))
    con.commit()
    con.close()


def returns_for(partiya_id):
    con = _con()
    rows = con.execute("SELECT * FROM qaytarishlar WHERE partiya_id = ? ORDER BY id", (partiya_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- To'lovlar (predoplata) ----------
def add_tolov(mijoz_id, summa, sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO tolovlar (mijoz_id, summa, sana, izoh, yaratilgan) VALUES (?, ?, ?, ?, ?)",
                      (mijoz_id, summa, sana, izoh, now_tk().isoformat()))
    con.commit()
    tid = cur.lastrowid
    con.close()
    return tid


def delete_tolov(tolov_id):
    con = _con()
    con.execute("DELETE FROM tolovlar WHERE id = ?", (tolov_id,))
    con.commit()
    con.close()


def tolovlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM tolovlar WHERE mijoz_id = ? ORDER BY id DESC", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def jami_tolov(mijoz_id):
    con = _con()
    r = con.execute("SELECT COALESCE(SUM(summa),0) FROM tolovlar WHERE mijoz_id = ?", (mijoz_id,)).fetchone()
    con.close()
    return r[0] or 0.0


def add_qoshimcha(mijoz_id, tur, summa, sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO qoshimcha (mijoz_id, tur, summa, sana, izoh, yaratilgan) VALUES (?, ?, ?, ?, ?, ?)",
                      (mijoz_id, tur, summa, sana, izoh, now_tk().isoformat()))
    con.commit()
    qid = cur.lastrowid
    con.close()
    return qid


def delete_qoshimcha(qid):
    con = _con()
    con.execute("DELETE FROM qoshimcha WHERE id = ?", (qid,))
    con.commit()
    con.close()


def qoshimcha_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM qoshimcha WHERE mijoz_id = ? ORDER BY id DESC", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Eslatmalar (to'lov va'dasi) ----------
def add_eslatma(mijoz_id, vada_sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO eslatmalar (mijoz_id, vada_sana, izoh, yuborildi, yaratilgan) VALUES (?, ?, ?, 0, ?)",
                      (mijoz_id, str(vada_sana)[:10], izoh, now_tk().isoformat()))
    con.commit()
    eid = cur.lastrowid
    con.close()
    return eid


def delete_eslatma(eid):
    con = _con()
    con.execute("DELETE FROM eslatmalar WHERE id = ?", (eid,))
    con.commit()
    con.close()


def eslatmalar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM eslatmalar WHERE mijoz_id = ? ORDER BY vada_sana", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def due_eslatmalar():
    """Va'da kuni kelgan (11:00 dan keyin) va hali yuborilmagan eslatmalar."""
    con = _con()
    rows = con.execute("SELECT * FROM eslatmalar WHERE COALESCE(yuborildi,0) = 0").fetchall()
    con.close()
    now = now_tk()
    today = now.date().isoformat()
    out = []
    for r in rows:
        vs = str(r["vada_sana"])[:10]
        if vs < today or (vs == today and now.hour >= 11):
            out.append(dict(r))
    return out


def mark_eslatma_sent(eid):
    con = _con()
    con.execute("UPDATE eslatmalar SET yuborildi = 1 WHERE id = ?", (eid,))
    con.commit()
    con.close()


def daily_rate(mijoz_id, today=None):
    """Mijozning hozirgi bir kunlik ijara narxi (qolgan × kunlik_narx yig'indisi)."""
    total = 0.0
    for p in partiyalar_of(mijoz_id):
        h = partiya_hisob(p, today)
        if h["qolgan"] > 0:
            total += h["qolgan"] * p["kunlik_narx"]
    return total


# ---------- Hisob-kitob ----------
def _billable_days(d0, dend):
    return max(0, (dend - d0).days - 1)


def _pdate(s):
    return date.fromisoformat(str(s)[:10])


def partiya_hisob(p, today=None, kesim=False):
    today = today or today_tk()
    issue = _pdate(p["chiqgan_sana"])
    daily = p["kunlik_narx"]
    narx = 0.0
    qaytgan = 0.0
    rets = returns_for(p["id"])
    if kesim:
        kes = str(today)[:10]
        rets = [r for r in rets if str(r["qaytgan_sana"])[:10] <= kes]
    rets_sorted = sorted(rets, key=lambda r: str(r["qaytgan_sana"])[:10])
    qaytgan_bill = 0.0
    for r in rets_sorted:
        cap = p["miqdor"] - qaytgan_bill
        bill_qty = r["miqdor"] if r["miqdor"] < cap else cap
        if bill_qty < 0:
            bill_qty = 0.0
        narx += bill_qty * daily * _billable_days(issue, _pdate(r["qaytgan_sana"]))
        qaytgan_bill += bill_qty
        qaytgan += r["miqdor"]
    qolgan_haqiqiy = p["miqdor"] - qaytgan
    qolgan = qolgan_haqiqiy if qolgan_haqiqiy > 0 else 0.0
    ortiqcha = (qaytgan - p["miqdor"]) if qaytgan > p["miqdor"] else 0.0
    kunlar = 0
    if qolgan > 0:
        kunlar = _billable_days(issue, today)
        narx += qolgan * daily * kunlar
    return {
        "id": p["id"], "partiya_raqam": p["partiya_raqam"], "mahsulot": p["mahsulot"],
        "miqdor": p["miqdor"], "qolgan": qolgan, "kunlik_narx": daily,
        "chiqgan_sana": str(p["chiqgan_sana"])[:10], "kunlar": kunlar, "narx": narx,
        "birlik": (p.get("birlik") if isinstance(p, dict) else None) or tovar_birlik(p["mahsulot"]),
        "qaytgan": qaytgan, "ortiqcha": ortiqcha,
        "qaytarishlar": [{"id": r["id"], "miqdor": r["miqdor"], "qaytgan_sana": str(r["qaytgan_sana"])[:10]} for r in rets],
    }


def mijoz_detail(mijoz_id, today=None, kesim=False):
    """kesim=True bo'lsa — o'sha sanadagi holat (keyingi harakatlar hisobga olinmaydi)."""
    today = today or today_tk()
    m = get_mijoz(mijoz_id)
    if not m:
        return None
    kes = str(today)[:10] if kesim else None
    raw = partiyalar_of(mijoz_id)
    if kes:
        raw = [p for p in raw if str(p["chiqgan_sana"])[:10] <= kes]
    ps = []
    for p in raw:
        h = partiya_hisob(p, today, kesim=kesim)
        h["zakaz_id"] = p.get("zakaz_id")
        h["manzil"] = p.get("manzil")
        h["brov_kim"] = p.get("brov_kim")
        h["brov_miqdor"] = p.get("brov_miqdor")
        ps.append(h)
    hisoblangan = sum(x["narx"] for x in ps)
    tolovlar_l = tolovlar_of(mijoz_id)
    qo = qoshimcha_of(mijoz_id)
    if kes:
        tolovlar_l = [t for t in tolovlar_l if str(t["sana"])[:10] <= kes]
        qo = [q for q in qo if str(q["sana"])[:10] <= kes]
    tolangan = sum(t["summa"] for t in tolovlar_l)
    yolkira = sum(x["summa"] for x in qo if x["tur"] == "yolkira")
    remont = sum(x["summa"] for x in qo if x["tur"] == "remont")

    # 2 qavatli guruh: zakaz (mahsulot bo'yicha jami) -> ichida chiqishlar
    zmap = {}
    for z in zakazlar_of(mijoz_id):
        zmap[z["id"]] = {
            "id": z["id"], "mahsulot": z["mahsulot"], "jami_miqdor": z["jami_miqdor"],
            "chiqishlar": [], "chiqdi": 0.0, "qolgan": 0.0, "narx": 0.0,
        }
    for h in ps:
        g = zmap.get(h.get("zakaz_id"))
        if not g:
            continue
        g["chiqishlar"].append(h)
        g["chiqdi"] += h["miqdor"]
        g["qolgan"] += h["qolgan"]
        g["narx"] += h["narx"]
    zakazlar_list = []
    for g in zmap.values():
        if not g["chiqishlar"] and (g["jami_miqdor"] or 0) <= 0:
            continue
        g["chiqishlar"].sort(key=lambda x: x["partiya_raqam"])
        g["qoldi"] = max(0.0, (g["jami_miqdor"] or 0) - g["chiqdi"])  # hali chiqarilmagan
        zakazlar_list.append(g)
    zakazlar_list.sort(key=lambda x: (x["mahsulot"] or "").lower())

    # Yetkazmalar: bir kunda chiqqan mahsulotlar = bitta karta (nakladnoy)
    deliv = {}
    for h in ps:
        key = h["chiqgan_sana"][:10]
        g = deliv.get(key)
        if not g:
            g = {"sana": key, "items": [], "jami_narx": 0.0, "jami_dona": 0.0, "qolgan_dona": 0.0}
            deliv[key] = g
        g["items"].append(h)
        g["jami_narx"] += h["narx"]
        g["jami_dona"] += h["miqdor"]
        g["qolgan_dona"] += h["qolgan"]
    for g in deliv.values():
        g["items"].sort(key=lambda x: x["partiya_raqam"])
    yetkazmalar = sorted(deliv.values(), key=lambda x: x["sana"], reverse=True)

    # Qolgan mahsulotlar (mahsulot bo'yicha jamlab)
    qmap = {}
    for h in ps:
        if h["qolgan"] == 0:
            continue          # minus bo'lsa ham ko'rsatamiz (ortiqcha qaytgan)
        key = (h["mahsulot"] or "").strip().lower()
        g = qmap.setdefault(key, {"mahsulot": h["mahsulot"], "qolgan": 0.0, "narx": 0.0,
                                  "birlik": h.get("birlik") or "ta", "manzillar": set()})
        g["qolgan"] += h["qolgan"]
        g["narx"] += h["narx"]
        if h.get("manzil"):
            g["manzillar"].add(h["manzil"])
    qolganlar = []
    for g in qmap.values():
        qolganlar.append({"mahsulot": g["mahsulot"], "qolgan": g["qolgan"], "narx": g["narx"],
                          "birlik": g.get("birlik") or "ta", "manzillar": sorted(g["manzillar"])})
    qolganlar = [q for q in qolganlar if abs(q["qolgan"]) > 1e-9]
    qolganlar.sort(key=lambda x: -x["qolgan"])

    # Qaytarishlar: bir kunda qaytgan mahsulotlar = bitta yozuv
    rgr = {}
    for h in ps:
        for r in h.get("qaytarishlar", []):
            key = r["qaytgan_sana"][:10]
            g = rgr.get(key)
            if not g:
                g = {"sana": key, "items": []}
                rgr[key] = g
            g["items"].append({
                "mahsulot": h["mahsulot"], "miqdor": r["miqdor"],
                "partiya_raqam": h["partiya_raqam"], "partiya_id": h["id"], "return_id": r["id"], "manzil": h.get("manzil"),
                "brov_kim": h.get("brov_kim"), "birlik": h.get("birlik"),
            })
    qaytarishlar_guruh = sorted(rgr.values(), key=lambda x: x["sana"], reverse=True)

    # Manzillar (ob'ektlar): qaysi tovar qaysi manzilda — faqat qolgani bor bo'lganlar
    mgr = {}
    for h in ps:
        if h["qolgan"] <= 0:
            continue
        key = (h.get("manzil") or "").strip() or "Manzil belgilanmagan"
        g = mgr.get(key)
        if not g:
            g = {"manzil": key, "items": [], "jami_narx": 0.0, "qolgan_dona": 0.0}
            mgr[key] = g
        g["items"].append(h)
        g["jami_narx"] += h["narx"]
        g["qolgan_dona"] += h["qolgan"]
    for g in mgr.values():
        g["items"].sort(key=lambda x: (x["mahsulot"] or "").lower())
    manzillar = sorted(mgr.values(), key=lambda x: (x["manzil"] == "Manzil belgilanmagan", x["manzil"].lower()))

    # Brovdan olinganlar: kimdan qaysi tovardan qancha
    bgr = {}
    for h in ps:
        kim = (h.get("brov_kim") or "").strip()
        bm = float(h.get("brov_miqdor") or 0)
        if not kim or bm <= 0:
            continue
        g = bgr.setdefault(kim, {"kim": kim, "items": [], "jami": 0.0, "jami_kunlik": 0.0})
        _kn = float(h.get("kunlik_narx") or 0)
        # Mijoz qaytarsa — brovdan olingan ulush ham qaytgan hisoblanadi (hali mijozda qolgani)
        _aktiv = min(bm, max(0.0, float(h.get("qolgan") or 0)))
        g["items"].append({"mahsulot": h["mahsulot"], "miqdor": bm,
                           "partiya_raqam": h["partiya_raqam"], "qolgan": _aktiv,
                           "narx": _kn, "kunlik": round(_aktiv * _kn)})
        g["jami"] += bm
        g["jami_kunlik"] += _aktiv * _kn
    for g in bgr.values():
        g["items"].sort(key=lambda x: (x["mahsulot"] or "").lower())
    brovdan = sorted(bgr.values(), key=lambda x: x["kim"].lower())

    # Qarz manbasi: Bizdan + har brov egasi (mijoz kartasida ajratib ko'rsatish uchun)
    _src = {}
    for h in ps:
        _narx = float(h.get("narx") or 0)
        _miq = float(h.get("miqdor") or 0)
        _bm = float(h.get("brov_miqdor") or 0)
        _kim = (h.get("brov_kim") or "").strip()
        if _kim and _bm > 0 and _miq > 0:
            _brovr = _narx * (min(_bm, _miq) / _miq)
            _src[_kim] = _src.get(_kim, 0.0) + _brovr
            _src[""] = _src.get("", 0.0) + (_narx - _brovr)
        else:
            _src[""] = _src.get("", 0.0) + _narx
    _src[""] = _src.get("", 0.0) + yolkira + remont
    _gross = sum(_src.values())
    if _gross > 0 and tolangan:
        for _k in list(_src):
            _src[_k] -= tolangan * (_src[_k] / _gross)
    qarz_manba = []
    if round(_src.get("", 0)) != 0:
        qarz_manba.append({"kim": "Bizdan", "brov": False, "summa": round(_src.get("", 0))})
    for _k, _v in sorted(((k, v) for k, v in _src.items() if k), key=lambda x: -x[1]):
        if round(_v) != 0:
            qarz_manba.append({"kim": _k, "brov": True, "summa": round(_v)})

    jami_qolgan_ = sum(x["qolgan"] for x in ps)
    _st = m.get("status")
    if _st != "sotuv":  # 'sotuv' qo'lda qo'yiladi, avtomat o'zgarmaydi
        _st = "faol" if jami_qolgan_ > 0 else ("nofaol" if ps else _st)

    return {
        "id": mijoz_id, "mijoz": m["ism"], "telefon": m["telefon"], "adres": m.get("adres"),
        "telefonlar": phone_list(m["telefon"]),
        "status": _st,
        "tolov_turi": m.get("tolov_turi"),
        "bolim": (m.get("bolim") or "ijara"),
        "token": m.get("token"),
        "lat": m.get("lat"), "lon": m.get("lon"),
        "partiyalar": ps,
        "zakazlar": zakazlar_list,
        "yetkazmalar": yetkazmalar,
        "manzillar": manzillar,
        "qolganlar": qolganlar,
        "brovdan": brovdan,
        "brovlar": brov_list(mijoz_id),
        "qaydlar": qaydlar_of(mijoz_id),
        "qayd": get_qayd(mijoz_id),
        "qaytarishlar_guruh": qaytarishlar_guruh,
        "jami": hisoblangan,
        "hisoblangan": hisoblangan,
        "yolkira": yolkira,
        "remont": remont,
        "tolangan": tolangan,
        "qolgan_qarz": hisoblangan + yolkira + remont - tolangan,
        "tolovlar": tolovlar_l,
        "kesim_sana": kes,
        "qoshimcha": qo,
        "eslatmalar": eslatmalar_of(mijoz_id),
        "jami_qolgan": sum(x["qolgan"] for x in ps),
        "kunlik": round(sum((x.get("qolgan", 0) or 0) * (x.get("kunlik_narx", 0) or 0) for x in ps)),
        "qarz_manba": qarz_manba,
    }


def mijozlar(today=None, bolim=None, arxiv=None):
    """bolim: 'ijara' | 'sotuv' | None (hammasi)"""
    today = today or today_tk()
    con = _con()
    if bolim:
        b = "sotuv" if str(bolim).lower().startswith("sot") else "ijara"
        if b == "ijara":
            ids = [r[0] for r in con.execute(
                "SELECT id FROM mijozlar WHERE bolim IS NULL OR bolim='' OR bolim='ijara' ORDER BY id").fetchall()]
        else:
            ids = [r[0] for r in con.execute("SELECT id FROM mijozlar WHERE bolim='sotuv' ORDER BY id").fetchall()]
    else:
        ids = [r[0] for r in con.execute("SELECT id FROM mijozlar ORDER BY id").fetchall()]
    con.close()
    res = []
    for mid in ids:
        d = mijoz_detail(mid, today)
        _arxiv = (d["qolgan_qarz"] == 0 and d["jami_qolgan"] == 0)
        res.append({
            "id": mid, "mijoz": d["mijoz"], "telefon": d["telefon"], "status": d["status"],
            "adres": d.get("adres"), "tolov_turi": d.get("tolov_turi"),
            "jami": d["jami"], "tolangan": d["tolangan"], "qolgan_qarz": d["qolgan_qarz"],
            "jami_qolgan": d["jami_qolgan"],
            "partiya_soni": len(d["partiyalar"]),
            "arxiv": _arxiv,
        })
    if arxiv is True:
        res = [x for x in res if x["arxiv"]]
    elif arxiv is False:
        res = [x for x in res if not x["arxiv"]]
    res.sort(key=lambda x: -x["qolgan_qarz"])
    return res


def kunlik(sana=None):
    """Berilgan kun (default bugun) bo'yicha chiqqan va qaytgan mollar."""
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con()
    prows = con.execute(
        """SELECT p.partiya_raqam, p.mahsulot, p.miqdor, p.kunlik_narx, m.ism AS mijoz
           FROM partiyalar p JOIN mijozlar m ON m.id = p.mijoz_id
           WHERE substr(p.chiqgan_sana,1,10) = ? ORDER BY m.ism""",
        (sana,)).fetchall()
    rrows = con.execute(
        """SELECT q.miqdor, p.mahsulot, m.ism AS mijoz
           FROM qaytarishlar q JOIN partiyalar p ON p.id = q.partiya_id
           JOIN mijozlar m ON m.id = p.mijoz_id
           WHERE substr(q.qaytgan_sana,1,10) = ? ORDER BY m.ism""",
        (sana,)).fetchall()
    con.close()
    return {
        "sana": sana,
        "chiqish": [dict(r) for r in prows],
        "qaytish": [dict(r) for r in rrows],
    }


# ---------- Gemini (AI) sarfini kuzatish ----------
def log_usage(model, in_tok, out_tok):
    try:
        con = _con()
        con.execute("INSERT INTO api_usage (sana, model, in_tok, out_tok) VALUES (?, ?, ?, ?)",
                    (today_tk().isoformat(), model or "", int(in_tok or 0), int(out_tok or 0)))
        con.commit()
        con.close()
    except Exception:
        pass


def oylik_sarf(oy=None):
    oy = oy or now_tk().strftime("%Y-%m")
    con = _con()
    r = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(in_tok),0), COALESCE(SUM(out_tok),0) FROM api_usage WHERE substr(sana,1,7)=?",
        (oy,)).fetchone()
    con.close()
    return {"oy": oy, "req": r[0] or 0, "in_tok": r[1] or 0, "out_tok": r[2] or 0}


# ---------- Sozlamalar ----------
def get_sozlama(kalit, default=None):
    con = _con()
    r = con.execute("SELECT qiymat FROM sozlamalar WHERE kalit = ?", (kalit,)).fetchone()
    con.close()
    return r[0] if r else default


def set_sozlama(kalit, qiymat):
    con = _con()
    if con.execute("SELECT 1 FROM sozlamalar WHERE kalit = ?", (kalit,)).fetchone():
        con.execute("UPDATE sozlamalar SET qiymat = ? WHERE kalit = ?", (str(qiymat), kalit))
    else:
        con.execute("INSERT INTO sozlamalar (kalit, qiymat) VALUES (?, ?)", (kalit, str(qiymat)))
    con.commit()
    con.close()


def get_limit_kun():
    """Pul yig'ish chegarasi — qarz necha kunlik ijaraga tenglashsa eslatiladi."""
    v = get_sozlama("limit_kun")
    if v is None:
        try:
            return int(os.getenv("LIMIT_KUN", "15"))
        except Exception:
            return 15
    try:
        return int(v)
    except Exception:
        return 15


def set_limit_kun(n):
    set_sozlama("limit_kun", int(n))


# ---------- Qarzdorlar (pul yig'ish) ----------
def set_yig_sana(mijoz_id, sana):
    con = _con()
    con.execute("UPDATE mijozlar SET yig_sana = ? WHERE id = ?", (str(sana)[:10] if sana else None, mijoz_id))
    con.commit()
    con.close()


def qarzdorlar(limit_kun=None, today=None, bolim=None):
    """Qarzi bor mijozlar. Har biriga: qarz, kunlik ijara, qarz necha kunlik ijaraga teng,
    va chegaradan oshgani (over) belgisi. Chegaradan oshganlar birinchi, qarz kattaligi bo'yicha."""
    limit_kun = get_limit_kun() if limit_kun is None else limit_kun
    today = today or today_tk()
    con = _con()
    if bolim:
        _b = "sotuv" if str(bolim).lower().startswith("sot") else "ijara"
        if _b == "ijara":
            rows = con.execute("SELECT id, yig_sana FROM mijozlar WHERE bolim IS NULL OR bolim='' OR bolim='ijara' ORDER BY id").fetchall()
        else:
            rows = con.execute("SELECT id, yig_sana FROM mijozlar WHERE bolim='sotuv' ORDER BY id").fetchall()
    else:
        rows = con.execute("SELECT id, yig_sana FROM mijozlar ORDER BY id").fetchall()
    con.close()
    out = []
    for row in rows:
        mid = row["id"]
        d = mijoz_detail(mid, today)
        qarz = d["qolgan_qarz"]
        if qarz <= 0:
            continue
        rate = daily_rate(mid, today)          # hozirgi kunlik ijara
        kun = (qarz / rate) if rate > 0 else None   # None = rental yo'q, lekin qarz bor
        over = (kun is None) or (kun >= limit_kun)
        out.append({
            "id": mid, "ism": d["mijoz"], "telefon": d["telefon"], "status": d["status"],
            "qarz": qarz, "rate": rate, "kun": kun, "over": over,
            "yig_sana": row["yig_sana"], "jami_qolgan": d["jami_qolgan"],
        })
    out.sort(key=lambda x: (not x["over"], -(x["kun"] if x["kun"] is not None else 1e9), -x["qarz"]))
    return out


# ================= OMBOR (ostatka) =================
def _ombor_norm(s):
    """Nom mosligini tekshirish uchun: qavs ichini olib, faqat harf/raqam/nuqta, kichik harf."""
    s = (s or "").lower()
    out, depth = [], 0
    for ch in s:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(ch for ch in "".join(out) if ch.isalnum() or ch == '.')


def _ombor_slug(s):
    r = []
    for ch in (s or "").lower():
        r.append(ch if ch.isalnum() else '-')
    return "".join(r).strip('-') or "tovar"


def ombor_list():
    con = _con()
    rows = con.execute("SELECT id, name, total, out_qty FROM ombor_mahsulot ORDER BY sort_order, name").fetchall()
    con.close()
    return [{"id": r["id"], "name": r["name"], "total": r["total"], "out": r["out_qty"],
             "omborda": r["total"] - r["out_qty"]} for r in rows]


def ombor_by_name(nom):
    key = _ombor_norm(nom)
    if not key:
        return None
    con = _con()
    rows = con.execute("SELECT id, name FROM ombor_mahsulot").fetchall()
    con.close()
    for r in rows:
        if _ombor_norm(r["name"]) == key:
            return r["id"]
    return None


def ombor_move(pid, tur, miqdor, izoh=None):
    """Qo'lda harakat (guard bilan). tur: out/ret/add/writeoff."""
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return {"ok": False, "xato": "Miqdor noto'g'ri"}
    if tur not in ("out", "ret", "add", "writeoff"):
        return {"ok": False, "xato": "tur"}
    con = _con()
    r = con.execute("SELECT total, out_qty, name FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "topilmadi"}
    total, out, name = r["total"], r["out_qty"], r["name"]
    if tur == "out":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        out += miqdor
    elif tur == "ret":
        if miqdor > out:
            con.close(); return {"ok": False, "xato": "Arendadagidan ko'p"}
        out -= miqdor
    elif tur == "add":
        total += miqdor
    elif tur == "writeoff":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        total -= miqdor
    con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (total, out, pid))
    ombor = total - out
    _cur = con.execute("INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, izoh, ts) VALUES (?,?,?,?,?,?,?)",
                (pid, name, tur, miqdor, ombor, (izoh or None), now_tk().isoformat()))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": out, "omborda": ombor}


def ombor_apply_by_name(nom, tur, miqdor):
    """Ijaradan avtomat chaqiriladi: nom bo'yicha topib out +/- qiladi. Ijarani bloklamaydi."""
    pid = ombor_by_name(nom)
    if not pid:
        return (False, None)
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return (False, None)
    con = _con()
    r = con.execute("SELECT total, out_qty, name FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    total, out, name = r["total"], r["out_qty"], r["name"]
    if tur == "out":
        out += miqdor
    elif tur == "ret":
        out = max(0, out - miqdor)
    else:
        con.close()
        return (False, None)
    con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (out, pid))
    ombor = total - out
    con.execute("INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, ts) VALUES (?,?,?,?,?,?)",
                (pid, name, "ij_" + tur, miqdor, ombor, now_tk().isoformat()))
    con.commit()
    con.close()
    return (True, name)


def ombor_set_total(pid, total):
    total = max(0, int(round(float(total or 0))))
    con = _con()
    r = con.execute("SELECT out_qty FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if not r:
        con.close(); return {"ok": False, "xato": "topilmadi"}
    out = min(r["out_qty"], total)
    con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (total, out, pid))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "total": total, "out": out, "omborda": total - out}


def ombor_add(name, total=0):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "xato": "nom"}
    total = max(0, int(round(float(total or 0))))
    con = _con()
    n = con.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM ombor_mahsulot").fetchone()[0]
    pid = _ombor_slug(name) + "-" + str(int(now_tk().timestamp()))
    con.execute("INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order) VALUES (?,?,?,0,?)",
                (pid, name, total, n))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": 0, "omborda": total}


def ombor_delete(pid):
    con = _con()
    con.execute("DELETE FROM ombor_tarix WHERE mahsulot_id=?", (pid,))
    con.execute("DELETE FROM ombor_mahsulot WHERE id=?", (pid,))
    con.commit()
    con.close()


def ombor_rename(pid, name):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "xato": "nom"}
    con = _con()
    con.execute("UPDATE ombor_mahsulot SET name=? WHERE id=?", (name, pid))
    con.execute("UPDATE ombor_tarix SET mahsulot_nom=? WHERE mahsulot_id=?", (name, pid))
    con.commit()
    con.close()
    return {"ok": True}


def ombor_history(pid=None, limit=200):
    con = _con()
    if pid:
        rows = con.execute("SELECT * FROM ombor_tarix WHERE mahsulot_id=? ORDER BY id DESC LIMIT ?", (pid, limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM ombor_tarix ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def ombor_names(bolim=None):
    con = _con()
    if bolim:
        rows = con.execute("SELECT name FROM ombor_mahsulot WHERE bolim=? ORDER BY sort_order, name", (_bl(bolim),)).fetchall()
    else:
        rows = con.execute("SELECT name FROM ombor_mahsulot ORDER BY sort_order, name").fetchall()
    con.close()
    return [r["name"] for r in rows]


def ombor_match_name(nom, cutoff=0.62):
    """Nomni ombordagi eng yaqin tovarga moslaydi.
    Qaytaradi: (to'g'ri_nom, aniqmi). Topilmasa (None, False)."""
    import difflib
    s = (nom or "").strip()
    if not s:
        return (None, False)
    pid = ombor_by_name(s)
    names = ombor_names()
    if pid:
        for n in names:
            if _ombor_norm(n) == _ombor_norm(s):
                return (n, True)
    if not names:
        return (None, False)
    key = _ombor_norm(s)
    norm_map = {_ombor_norm(n): n for n in names}
    # 1) ichma-ich (masalan "lesa 80" ~ "lesa")
    for k, n in norm_map.items():
        if k and (k in key or key in k) and abs(len(k) - len(key)) <= 4:
            return (n, False)
    # 2) imloviy yaqinlik
    best = difflib.get_close_matches(key, list(norm_map.keys()), n=1, cutoff=cutoff)
    if best:
        return (norm_map[best[0]], False)
    return (None, False)


# ================= BROVDAN (boshqadan olib turilgan) =================
def brov_add(kim, mahsulot, miqdor, sana=None, izoh=None, mijoz_id=None, kunlik_narx=0):
    kim = (kim or "").strip()
    mahsulot = (mahsulot or "").strip()
    try:
        miqdor = float(miqdor)
    except Exception:
        miqdor = 0
    if not kim or not mahsulot or miqdor <= 0:
        return {"ok": False, "xato": "Kim, mahsulot va soni kerak"}
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con()
    try:
        kunlik_narx = float(kunlik_narx or 0)
    except Exception:
        kunlik_narx = 0
    cur = con.execute("INSERT INTO brovlar (kim, mahsulot, miqdor, sana, izoh, yaratilgan, mijoz_id, kunlik_narx) VALUES (?,?,?,?,?,?,?,?)",
                      (kim, mahsulot, miqdor, sana, (izoh or None), now_tk().isoformat(), mijoz_id, kunlik_narx))
    con.commit()
    bid = cur.lastrowid
    con.close()
    return {"ok": True, "id": bid}


def brov_return(brov_id, miqdor, sana=None):
    try:
        miqdor = float(miqdor)
    except Exception:
        miqdor = 0
    if miqdor <= 0:
        return {"ok": False, "xato": "Soni noto'g'ri"}
    con = _con()
    r = con.execute("SELECT miqdor FROM brovlar WHERE id=?", (brov_id,)).fetchone()
    if not r:
        con.close(); return {"ok": False, "xato": "Topilmadi"}
    q = con.execute("SELECT COALESCE(SUM(miqdor),0) FROM brov_qaytarish WHERE brov_id=?", (brov_id,)).fetchone()[0]
    qolgan = float(r[0]) - float(q or 0)
    if miqdor > qolgan:
        miqdor = qolgan
    if miqdor <= 0:
        con.close(); return {"ok": False, "xato": "Hammasi qaytarilgan"}
    con.execute("INSERT INTO brov_qaytarish (brov_id, miqdor, sana) VALUES (?,?,?)",
                (brov_id, miqdor, str(sana or today_tk().isoformat())[:10]))
    con.commit()
    con.close()
    return {"ok": True, "miqdor": miqdor}


def brov_delete(brov_id):
    con = _con()
    con.execute("DELETE FROM brov_qaytarish WHERE brov_id=?", (brov_id,))
    con.execute("DELETE FROM brovlar WHERE id=?", (brov_id,))
    con.commit()
    con.close()


def brov_ret_delete(ret_id):
    con = _con()
    con.execute("DELETE FROM brov_qaytarish WHERE id=?", (ret_id,))
    con.commit()
    con.close()


def brov_list(mijoz_id=None):
    """Kimdan qancha olingan / qaytarilgan / qolgan — odam bo'yicha guruh."""
    con = _con()
    if mijoz_id is None:
        rows = con.execute("SELECT * FROM brovlar ORDER BY sana DESC, id DESC").fetchall()
    else:
        rows = con.execute("SELECT * FROM brovlar WHERE mijoz_id=? ORDER BY sana DESC, id DESC",
                           (mijoz_id,)).fetchall()
    rets = con.execute("SELECT * FROM brov_qaytarish ORDER BY id").fetchall()
    con.close()
    rmap = {}
    for r in rets:
        rmap.setdefault(r["brov_id"], []).append(dict(r))
    bugun = today_tk()
    gr = {}
    for b in rows:
        b = dict(b)
        rets_b = rmap.get(b["id"], [])
        qaytgan = sum(x["miqdor"] for x in rets_b)
        b["qaytgan"] = qaytgan
        b["qolgan"] = max(0.0, float(b["miqdor"]) - qaytgan)
        b["qaytarishlar"] = rets_b
        # Pul: har qism o'z kuni bo'yicha (chiqgan va qaytgan kun hisobmas)
        narx = float(b.get("kunlik_narx") or 0)
        summa, kunlar = 0.0, 0
        if narx > 0:
            try:
                d0 = date.fromisoformat(str(b["sana"])[:10])
                for rr in rets_b:
                    dr = date.fromisoformat(str(rr["sana"])[:10])
                    k = max(0, (dr - d0).days - 1)
                    summa += narx * float(rr["miqdor"]) * k
                kq = max(0, (bugun - d0).days - 1)
                summa += narx * b["qolgan"] * kq
                kunlar = kq
            except Exception:
                pass
        b["kunlar"] = kunlar
        b["summa"] = summa
        g = gr.setdefault(b["kim"], {"kim": b["kim"], "items": [], "jami": 0.0, "qolgan": 0.0, "summa": 0.0})
        g["items"].append(b)
        g["jami"] += float(b["miqdor"])
        g["qolgan"] += b["qolgan"]
        g["summa"] += summa
    out = sorted(gr.values(), key=lambda x: (-x["qolgan"], x["kim"].lower()))
    return out


# ---------- Qaydlar (o'zimiz uchun izoh) ----------
def qayd_add(mijoz_id, matn, sana=None):
    matn = (matn or "").strip()
    if not matn:
        return {"ok": False, "xato": "Matn bo'sh"}
    con = _con()
    con.execute("INSERT INTO qaydlar (mijoz_id, matn, sana, yaratilgan) VALUES (?,?,?,?)",
                (mijoz_id, matn, str(sana or today_tk().isoformat())[:10], now_tk().isoformat()))
    con.commit()
    con.close()
    return {"ok": True}


def qayd_delete(qid):
    con = _con()
    con.execute("DELETE FROM qaydlar WHERE id=?", (qid,))
    con.commit()
    con.close()


def qaydlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM qaydlar WHERE mijoz_id=? ORDER BY sana DESC, id DESC",
                       (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Nom to'g'rilash / ombor qayta hisoblash ----------
def rename_mahsulot(eski, yangi):
    """Barcha partiyalarda mahsulot nomini almashtiradi (nom normalizatsiyasi bo'yicha)."""
    eski_n = _ombor_norm(eski)
    yangi = (yangi or "").strip()
    if not eski_n or not yangi:
        return {"ok": False, "xato": "Eski va yangi nom kerak"}
    con = _con()
    rows = con.execute("SELECT id, mahsulot FROM partiyalar").fetchall()
    ids = [r["id"] for r in rows if _ombor_norm(r["mahsulot"]) == eski_n]
    for pid in ids:
        con.execute("UPDATE partiyalar SET mahsulot=? WHERE id=?", (yangi, pid))
    zrows = con.execute("SELECT id, mahsulot FROM zakazlar").fetchall()
    zids = [r["id"] for r in zrows if _ombor_norm(r["mahsulot"]) == eski_n]
    for zid in zids:
        con.execute("UPDATE zakazlar SET mahsulot=? WHERE id=?", (yangi, zid))
    con.commit()
    con.close()
    return {"ok": True, "partiya": len(ids), "zakaz": len(zids)}


def partiya_nomlari():
    """Partiyalarda uchraydigan mahsulot nomlari + nechta partiyada bor + ombordagi mosligi."""
    con = _con()
    rows = con.execute("SELECT mahsulot, COUNT(*) c FROM partiyalar GROUP BY mahsulot ORDER BY c DESC").fetchall()
    con.close()
    out = []
    for r in rows:
        nom = r["mahsulot"]
        pid = ombor_by_name(nom)
        out.append({"nom": nom, "soni": r["c"], "omborda_bor": pid is not None})
    return out


def ombor_recalc(today=None):
    """Ombordagi 'arendada' sonini partiyalardan qayta hisoblaydi.
    Brovdan olingan ulush hisobga olinmaydi. Nomi ombordagi bilan mos kelmaganlar alohida qaytariladi."""
    today = today or today_tk()
    con = _con()
    prows = con.execute("SELECT * FROM partiyalar").fetchall()
    con.close()
    hisob, nomos = {}, {}
    for p in prows:
        p = dict(p)
        h = partiya_hisob(p, today)
        qolgan = float(h["qolgan"])
        if qolgan <= 0:
            continue
        m = float(p.get("miqdor") or 0)
        b = min(float(p.get("brov_miqdor") or 0), m)
        oz = qolgan * ((m - b) / m) if m > 0 else qolgan   # brovdan ulushi chiqarib tashlanadi
        if oz <= 0:
            continue
        pid = ombor_by_name(p["mahsulot"])
        if pid:
            hisob[pid] = hisob.get(pid, 0.0) + oz
        else:
            nomos[p["mahsulot"]] = nomos.get(p["mahsulot"], 0.0) + oz

    con = _con()
    ozgargan = []
    for row in con.execute("SELECT id, name, total, out_qty FROM ombor_mahsulot").fetchall():
        yangi = int(round(hisob.get(row["id"], 0.0)))
        if yangi != int(row["out_qty"]):
            ozgargan.append({"name": row["name"], "eski": int(row["out_qty"]), "yangi": yangi,
                             "omborda": int(row["total"]) - yangi})
            con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (yangi, row["id"]))
    con.commit()
    con.close()
    return {"ok": True, "ozgargan": ozgargan,
            "nomos": sorted(nomos.items(), key=lambda x: -x[1])}


def get_qayd(mijoz_id):
    """Mijozning yagona qayd matni. Eski alohida qaydlar bo'lsa — birlashtiriladi."""
    con = _con()
    r = con.execute("SELECT qayd FROM mijozlar WHERE id=?", (mijoz_id,)).fetchone()
    cur = (r[0] if r else None)
    con.close()
    if cur is not None:
        return cur
    eski = qaydlar_of(mijoz_id)
    if eski:
        return "\n".join(f"{str(q['sana'])[:10]} — {q['matn']}" for q in reversed(eski))
    return ""


def set_qayd(mijoz_id, matn):
    con = _con()
    con.execute("UPDATE mijozlar SET qayd=? WHERE id=?", (matn or "", mijoz_id))
    con.commit()
    con.close()
    return {"ok": True}


# ---------- Tovar lug'ati (nom tekshirish uchun) ----------
# (nom, birlik): "kom" — komplekt (1 kom = 2 ta), "ta" — dona
TOVAR_DEFAULT = [
    ("Oyoq 2m", "kom"), ("Qaychi 2m", "kom"), ("Oyoq 1.5m", "kom"), ("Qaychi 1.5m", "kom"),
    ("Rezba 1m", "ta"), ("Univilka", "ta"), ("Soedinitel", "ta"), ("Balka 3m", "ta"),
    ("Tayrot", "ta"), ("Gayka tayrot", "ta"),
    ("Lesa oyoq", "kom"), ("Lesa80 oyoq", "kom"), ("Lesa qaychi", "kom"),
    ("Taxta", "ta"), ("Balon", "ta"),
    ("Stoyka 4m", "ta"), ("Stoyka 4.5m", "ta"), ("Stoyka 5m", "ta"),
    ("Stoyka 5.5m", "ta"), ("Stoyka 1.2m", "ta"), ("Lyulka", "kom"),
]
KOM_TA = 2.0   # 1 komplekt = 2 ta


def tovar_juftlar():
    """[(nom, birlik), ...] — sozlamadan yoki default."""
    v = get_sozlama("tovar_royxat")
    if v:
        out = []
        for x in v.replace(",", "\n").split("\n"):
            x = x.strip()
            if not x:
                continue
            if "|" in x:
                nom, b = x.split("|", 1)
                out.append((nom.strip(), (b.strip().lower() or "ta")))
            else:
                p = x.rsplit(" ", 1)
                if len(p) == 2 and p[1].lower() in ("kom", "komplekt", "ta", "dona"):
                    out.append((p[0].strip(), "kom" if p[1].lower().startswith("kom") else "ta"))
                else:
                    out.append((x, "ta"))
        if out:
            return out
    return list(TOVAR_DEFAULT)


def tovar_royxat():
    """Faqat nomlar (tekshirish uchun)."""
    return [n for n, _b in tovar_juftlar()]


def tovar_barcha():
    """Tekshirish uchun to'liq ro'yxat: lug'at + ombordagi tovarlar."""
    out, korilgan = [], set()
    for n in tovar_royxat():
        k = _ombor_norm(n)
        if k and k not in korilgan:
            korilgan.add(k)
            out.append(n)
    try:
        for n in ombor_names():
            k = _ombor_norm(n)
            if k and k not in korilgan:
                korilgan.add(k)
                out.append(n)
    except Exception:
        pass
    return out


def tovar_birlik(nom):
    """Tovarning asosiy birligi: 'kom' yoki 'ta'."""
    key = _ombor_norm(nom)
    for n, b in tovar_juftlar():
        if _ombor_norm(n) == key:
            return b
    return "ta"


def set_tovar_royxat(lst):
    if isinstance(lst, str):
        lst = [x.strip() for x in lst.replace(",", "\n").split("\n") if x.strip()]
    satr = []
    for x in lst:
        if isinstance(x, (list, tuple)):
            satr.append(f"{x[0]}|{x[1]}")
        else:
            satr.append(str(x))
    set_sozlama("tovar_royxat", "\n".join(satr))
    return {"ok": True, "soni": len(satr)}


def ombor_koeff(nom, yozilgan_birlik):
    """Ombordan qancha ayirish kerakligi koeffitsienti.
    Tovar 'kom' da yuritilsa: 'kom' yozilsa 1, 'ta' yozilsa 0.5."""
    asos = tovar_birlik(nom)
    y = (yozilgan_birlik or "").lower()
    if asos == "kom":
        if y.startswith("ta") or y.startswith("don"):
            return 1.0 / KOM_TA
        return 1.0
    # asos 'ta' bo'lsa: 'kom' yozilsa 1 kom = 2 ta
    if y.startswith("kom"):
        return KOM_TA
    return 1.0


def tovar_match(nom, cutoff=0.58):
    """Ro'yxatdagi eng yaqin tovarni topadi.
    Qaytaradi: (to'g'ri_nom | None, aniqmi, taklif_ro'yxati)."""
    import difflib
    s = (nom or "").strip()
    key = _ombor_norm(s)
    names = tovar_barcha()
    if not key or not names:
        return (None, False, [])
    # aniq moslik
    for n in names:
        if _ombor_norm(n) == key:
            return (n, True, [])

    ball = []
    for idx, n in enumerate(names):
        k = _ombor_norm(n)
        r = difflib.SequenceMatcher(None, key, k).ratio()
        for w in n.lower().replace("*", " ").split():
            wn = _ombor_norm(w)
            if wn:
                r = max(r, difflib.SequenceMatcher(None, key, wn).ratio() * 0.97)
                if len(key) >= 3 and wn.startswith(key):
                    r = max(r, 0.85)
        if len(key) >= 3 and key in k:
            r = max(r, 0.9)
        if r >= 0.5:
            ball.append((-r, idx, n))     # idx — ro'yxat tartibi (lug'at oldinda)
    if not ball:
        return (None, False, [])
    ball.sort()
    top_r, _i, top_n = -ball[0][0], ball[0][1], ball[0][2]

    # Bir xil tovarning turli yozilishi (Soedinitel / Soyedinitel) — bitta deb qaraymiz
    def _bir_xil(a, b):
        return difflib.SequenceMatcher(None, _ombor_norm(a), _ombor_norm(b)).ratio() >= 0.80

    boshqa = []
    for negr, _ix, n in ball[1:]:
        if not _bir_xil(top_n, n):
            boshqa.append((-negr, n))

    yolgiz = (not boshqa) or ((top_r - boshqa[0][0]) >= 0.12)
    if yolgiz and top_r >= cutoff:
        return (top_n, False, [top_n])

    taklif = [top_n] + [n for _r, n in boshqa[:2]]
    return (None, False, taklif)

"""Ijara hisobi — ma'lumotlar bazasi (SQLite).

Mijoz = alohida shaxs (id, ism, telefon). Bir xil ismli mijozlar telefon bilan farqlanadi.
Hisob qoidasi: chiqgan kun HAM, qaytgan kun HAM hisoblanmaydi.
"""
import os
import sqlite3
from datetime import datetime, date
from pathlib import Path
try:
    from zoneinfo import ZoneInfo
    TASHKENT = ZoneInfo("Asia/Tashkent")
except Exception:
    TASHKENT = None

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).parent))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "arenda.db"

# Birinchi admin (ega) — bazada bo'lsa ham, bo'lmasa ham DOIM admin, o'chib ketmaydi.
OWNER_ID = int(os.getenv("OWNER_ID", "7589459697"))

# Qo'shimcha adminlar — muhit o'zgaruvchisidan: EXTRA_ADMINS="111,222" (vergul bilan Telegram ID).
# Ega (OWNER_ID) doim ro'yxatda. Kodda qattiq ID yo'q.
EXTRA_ADMINS = {OWNER_ID} | {int(x) for x in os.getenv("EXTRA_ADMINS", "").replace(" ", "").split(",") if x.isdigit()}


def now_tk():
    if TASHKENT:
        return datetime.now(TASHKENT).replace(tzinfo=None)
    return datetime.utcnow()


def today_tk():
    return now_tk().date()


def _con():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    con = _con()
    con.execute("""CREATE TABLE IF NOT EXISTS mijozlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ism TEXT NOT NULL, telefon TEXT, adres TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS partiyalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mijoz_id INTEGER NOT NULL,
        partiya_raqam INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, miqdor REAL NOT NULL, kunlik_narx REAL NOT NULL,
        chiqgan_sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS qaytarishlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, partiya_id INTEGER NOT NULL,
        miqdor REAL NOT NULL, qaytgan_sana TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS tolovlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        summa REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS qoshimcha (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        tur TEXT NOT NULL, summa REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS eslatmalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        vada_sana TEXT NOT NULL, izoh TEXT, yuborildi INTEGER DEFAULT 0, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT, sana TEXT, model TEXT,
        in_tok INTEGER DEFAULT 0, out_tok INTEGER DEFAULT 0)""")

    # Eski versiyalardan ko'chirish: agar 'mijoz' (matn) ustuni bo'lsa —
    # mijoz_id ni to'ldirib, eski majburiy 'mijoz' ustunini butunlay olib tashlaymiz.
    cols = [r[1] for r in con.execute("PRAGMA table_info(partiyalar)").fetchall()]
    if "mijoz" in cols:
        if "mijoz_id" not in cols:
            con.execute("ALTER TABLE partiyalar ADD COLUMN mijoz_id INTEGER")
        # Bo'sh mijoz_id larni to'ldirish (ism bo'yicha mavjud mijozga bog'lash yoki yaratish)
        miss = con.execute("SELECT id, mijoz FROM partiyalar WHERE mijoz_id IS NULL AND mijoz IS NOT NULL").fetchall()
        for rid, nm in miss:
            m = con.execute("SELECT id FROM mijozlar WHERE LOWER(TRIM(ism))=LOWER(TRIM(?)) LIMIT 1", (nm,)).fetchone()
            cid = m[0] if m else con.execute(
                "INSERT INTO mijozlar (ism, telefon, yaratilgan) VALUES (?, NULL, ?)",
                (nm, now_tk().isoformat())).lastrowid
            con.execute("UPDATE partiyalar SET mijoz_id = ? WHERE id = ?", (cid, rid))
        # Jadvalni yangi sxema bilan qayta qurish (eski 'mijoz' ustunisiz)
        con.execute("DROP TABLE IF EXISTS partiyalar_new")
        con.execute("""CREATE TABLE partiyalar_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
            partiya_raqam INTEGER NOT NULL, mahsulot TEXT NOT NULL, miqdor REAL NOT NULL,
            kunlik_narx REAL NOT NULL, chiqgan_sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")
        con.execute("""INSERT INTO partiyalar_new
            (id, mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan)
            SELECT id, mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan
            FROM partiyalar WHERE mijoz_id IS NOT NULL""")
        con.execute("DROP TABLE partiyalar")
        con.execute("ALTER TABLE partiyalar_new RENAME TO partiyalar")

    # Manzil ustuni (eski bazalarga ham qo'shiladi)
    mcols = [r[1] for r in con.execute("PRAGMA table_info(mijozlar)").fetchall()]
    if "adres" not in mcols:
        con.execute("ALTER TABLE mijozlar ADD COLUMN adres TEXT")
    if "status" not in mcols:
        con.execute("ALTER TABLE mijozlar ADD COLUMN status TEXT")

    # Xodimlar (botga kirish huquqi). rol: 'admin' yoki 'xodim'.
    con.execute("""CREATE TABLE IF NOT EXISTS xodimlar (
        id INTEGER PRIMARY KEY,
        ism TEXT, rol TEXT NOT NULL DEFAULT 'xodim',
        qoshgan_id INTEGER, yaratilgan TEXT NOT NULL)""")
    xcols = [r[1] for r in con.execute("PRAGMA table_info(xodimlar)").fetchall()]
    if "login" not in xcols:
        con.execute("ALTER TABLE xodimlar ADD COLUMN login TEXT")
    if "parol_hash" not in xcols:
        con.execute("ALTER TABLE xodimlar ADD COLUMN parol_hash TEXT")
    # Ega doim admin
    con.execute("INSERT OR IGNORE INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, ?, 'admin', ?, ?)",
                (OWNER_ID, "Ega", OWNER_ID, now_tk().isoformat()))
    con.execute("UPDATE xodimlar SET rol='admin' WHERE id=?", (OWNER_ID,))
    # Eski ALLOWED_USER_IDS ni bir marta ko'chirish (xodim sifatida) — mavjud xodimlar kirishdan chiqib qolmasin
    for tok in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(","):
        if tok.isdigit() and int(tok) != OWNER_ID:
            con.execute("INSERT OR IGNORE INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, NULL, 'xodim', ?, ?)",
                        (int(tok), OWNER_ID, now_tk().isoformat()))

    # Sozlamalar (masalan pul yig'ish chegarasi — necha kunlik ijara)
    con.execute("CREATE TABLE IF NOT EXISTS sozlamalar (kalit TEXT PRIMARY KEY, qiymat TEXT)")
    # Pul yig'ish eslatmasi oxirgi yuborilgan sana (har mijozga)
    mcols2 = [r[1] for r in con.execute("PRAGMA table_info(mijozlar)").fetchall()]
    if "yig_sana" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN yig_sana TEXT")
    if "qayd" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN qayd TEXT")
    if "tolov_turi" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN tolov_turi TEXT")
    if "predoplata" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN predoplata INTEGER DEFAULT 0")
    if "bolim" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN bolim TEXT")
        con.execute("UPDATE mijozlar SET bolim='ijara' WHERE bolim IS NULL OR bolim=''")
    if "token" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN token TEXT")
    if "lat" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN lat REAL")
    if "lon" not in mcols2:
        con.execute("ALTER TABLE mijozlar ADD COLUMN lon REAL")
    # Havolasi yo'q mijozlarga token beramiz (bir marta, keyin o'zgarmaydi)
    import secrets as _sec
    for r in con.execute("SELECT id FROM mijozlar WHERE token IS NULL OR token=''").fetchall():
        con.execute("UPDATE mijozlar SET token=? WHERE id=?", (_sec.token_urlsafe(9), r[0]))

    # Zakazlar (2 qavatli model): mahsulot bo'yicha umumiy buyurtma. Chiqishlar (partiyalar) shunga bog'lanadi.
    con.execute("""CREATE TABLE IF NOT EXISTS zakazlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, jami_miqdor REAL NOT NULL DEFAULT 0, yaratilgan TEXT NOT NULL)""")
    pcols = [r[1] for r in con.execute("PRAGMA table_info(partiyalar)").fetchall()]
    if "zakaz_id" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN zakaz_id INTEGER")
    if "manzil" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN manzil TEXT")
    if "brov_kim" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN brov_kim TEXT")
    if "brov_miqdor" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN brov_miqdor REAL")
    if "birlik" not in pcols:
        con.execute("ALTER TABLE partiyalar ADD COLUMN birlik TEXT")
    # Eski partiyalarni zakazga bog'lash: har (mijoz, mahsulot) uchun bitta zakaz, jami = chiqqanlar yig'indisi
    orphans = con.execute(
        "SELECT DISTINCT mijoz_id, mahsulot FROM partiyalar WHERE zakaz_id IS NULL").fetchall()
    for mid, mah in orphans:
        z = con.execute("SELECT id FROM zakazlar WHERE mijoz_id=? AND LOWER(TRIM(mahsulot))=LOWER(TRIM(?)) LIMIT 1",
                        (mid, mah)).fetchone()
        if z:
            zid = z[0]
        else:
            summ = con.execute("SELECT COALESCE(SUM(miqdor),0) FROM partiyalar WHERE mijoz_id=? AND mahsulot=?",
                               (mid, mah)).fetchone()[0]
            zid = con.execute("INSERT INTO zakazlar (mijoz_id, mahsulot, jami_miqdor, yaratilgan) VALUES (?,?,?,?)",
                              (mid, mah, summ, now_tk().isoformat())).lastrowid
        con.execute("UPDATE partiyalar SET zakaz_id=? WHERE mijoz_id=? AND mahsulot=? AND zakaz_id IS NULL",
                    (zid, mid, mah))

    # ---------- Haydovchilar ----------
    con.execute("""CREATE TABLE IF NOT EXISTS haydovchilar (
        id INTEGER PRIMARY KEY, ism TEXT, telefon TEXT,
        faol INTEGER NOT NULL DEFAULT 1, yaratilgan TEXT NOT NULL)""")
    try:
        con.execute("ALTER TABLE haydovchilar ADD COLUMN kuzat_token TEXT")
    except Exception:
        pass
    con.execute("""CREATE TABLE IF NOT EXISTS gps_nuqta (
        id INTEGER PRIMARY KEY AUTOINCREMENT, hid INTEGER, lat REAL, lon REAL,
        vaqt TEXT, acc REAL)""")

    # ---------- Yetkazma vazifalari (haydovchi uchun) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS vazifalar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT,
        mijoz_id INTEGER NOT NULL, tur TEXT NOT NULL DEFAULT 'yetkazish',
        manzil TEXT, lat REAL, lon REAL, izoh TEXT,
        haydovchi TEXT, holat TEXT NOT NULL DEFAULT 'yangi',
        sana TEXT, yaratilgan TEXT NOT NULL, bajarilgan TEXT,
        rasm TEXT, imzo TEXT, qabul_qildi TEXT)""")
    vcols = [r[1] for r in con.execute("PRAGMA table_info(vazifalar)").fetchall()]
    if "mijoz_nom" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN mijoz_nom TEXT")
    if "telefon" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN telefon TEXT")
    if "haydovchi_id" not in vcols:
        con.execute("ALTER TABLE vazifalar ADD COLUMN haydovchi_id INTEGER")
    con.execute("""CREATE TABLE IF NOT EXISTS vazifa_tovar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, vazifa_id INTEGER NOT NULL,
        mahsulot TEXT NOT NULL, miqdor REAL NOT NULL,
        birlik TEXT, kunlik_narx REAL DEFAULT 0)""")

    # ---------- Brovdan (boshqadan olib turilgan) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS brovlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kim TEXT NOT NULL, mahsulot TEXT NOT NULL,
        miqdor REAL NOT NULL, sana TEXT NOT NULL, izoh TEXT, yaratilgan TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS brov_qaytarish (
        id INTEGER PRIMARY KEY AUTOINCREMENT, brov_id INTEGER NOT NULL,
        miqdor REAL NOT NULL, sana TEXT NOT NULL)""")
    bcols = [r[1] for r in con.execute("PRAGMA table_info(brovlar)").fetchall()]
    if "mijoz_id" not in bcols:
        con.execute("ALTER TABLE brovlar ADD COLUMN mijoz_id INTEGER")
    if "kunlik_narx" not in bcols:
        con.execute("ALTER TABLE brovlar ADD COLUMN kunlik_narx REAL DEFAULT 0")
    # O'zimiz uchun qaydlar (eslatmasiz, shunchaki yozib qo'yish)
    con.execute("""CREATE TABLE IF NOT EXISTS qaydlar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mijoz_id INTEGER NOT NULL,
        matn TEXT NOT NULL, sana TEXT NOT NULL, yaratilgan TEXT NOT NULL)""")

    # ---------- Ombor (ostatka) ----------
    con.execute("""CREATE TABLE IF NOT EXISTS ombor_mahsulot (
        id TEXT PRIMARY KEY, name TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0, out_qty INTEGER NOT NULL DEFAULT 0,
        sort_order INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ombor_tarix (
        id INTEGER PRIMARY KEY AUTOINCREMENT, mahsulot_id TEXT, mahsulot_nom TEXT,
        tur TEXT, miqdor INTEGER, ombor_after INTEGER, izoh TEXT, ts TEXT NOT NULL)""")
    for _c in ("izoh TEXT", "bolim TEXT"):
        try:
            con.execute(f"ALTER TABLE ombor_tarix ADD COLUMN {_c}")
        except Exception:
            pass
    c = con.execute("SELECT COUNT(*) FROM ombor_mahsulot").fetchone()[0]
    if c == 0:
        seed = [
            ("Lyulka", 38, 28), ("Fasadni lesa (Yashil lesa)", 2626, 2235),
            ("Fasad krest (yashil)", 48, 0), ("Stoyka 1.2 m", 202, 0),
            ("Stoyka 1 m", 294, 0), ("Stoyka 4 m", 4087, 3928),
            ("Stoyka 4.5 m", 818, 816), ("Stoyka 5 m", 4280, 3964),
            ("Stoyka 5.5 m", 351, 290), ("Lesa 80", 130, 126),
            ("Qizil havoza", 32, 0), ("Monolit lesa 1.5 m", 600, 425),
            ("Monolit lesa 2 m", 2398, 2178), ("Soyedinitel", 6662, 3502),
            ("Rezba", 9023, 5651), ("Univilka", 5773, 4399),
            ("Tayrot 1 m", 2789, 1674), ("Tayrot 1.2 m", 466, 466),
            ("Taxta", 2839, 2597), ("Balka 3 m", 2712, 1698),
            ("Balka 3.3 m", 10, 0),
        ]
        for i, (nom, total, out) in enumerate(seed):
            pid = _ombor_slug(nom) + f"-{i}"
            con.execute("INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order) VALUES (?,?,?,?,?)",
                        (pid, nom, total, out, i))

    con.commit()
    con.close()


# ---------- Mijozlar ----------
def clean_phone(s):
    if not s:
        return None
    d = "".join(c for c in str(s) if c.isdigit())
    return d or None


def clean_phones(s):
    """Bir nechta raqamni ajratadi. Vergul, probel, tire — hammasi bo'ladi.
    Standart raqam uzunligi (9 yoki 12 xona) bo'yicha guruhlaydi, shunda
    '90 123 45 67' bitta raqam, '935053646 933979230' ikkita raqam bo'ladi."""
    if not s:
        return None
    import re
    tokens = [t for t in re.split(r"\D+", str(s)) if t]  # faqat raqam bo'laklari
    numbers = []
    cur = ""
    for tok in tokens:
        cur += tok
        if len(cur) == 9 or len(cur) >= 12:  # to'liq raqam yig'ildi
            numbers.append(cur)
            cur = ""
    if cur:
        numbers.append(cur)
    return ", ".join(numbers) or None


def phone_list(s):
    """Mijozning raqamlari ro'yxati (faqat raqamlar)."""
    if not s:
        return []
    import re
    return [d for p in re.split(r"[,;\n/]+", str(s)) if (d := "".join(c for c in p if c.isdigit()))]


def add_mijoz(ism, telefon=None, bolim="ijara", adres=None):
    bolim = "sotuv" if str(bolim or "").lower().startswith("sot") else "ijara"
    con = _con()
    import secrets as _sec
    cur = con.execute(
        "INSERT INTO mijozlar (ism, telefon, adres, yaratilgan, bolim, token) VALUES (?, ?, ?, ?, ?, ?)",
        (ism.strip(), clean_phones(telefon), (adres or "").strip() or None,
         now_tk().isoformat(), bolim, _sec.token_urlsafe(9)))
    con.commit()
    mid = cur.lastrowid
    con.close()
    return mid


def update_mijoz(mijoz_id, ism, telefon, adres=None):
    con = _con()
    if adres is None:
        con.execute("UPDATE mijozlar SET ism = ?, telefon = ? WHERE id = ?",
                    (ism.strip(), clean_phones(telefon), mijoz_id))
    else:
        con.execute("UPDATE mijozlar SET ism = ?, telefon = ?, adres = ? WHERE id = ?",
                    (ism.strip(), clean_phones(telefon), (adres or "").strip() or None, mijoz_id))
    con.commit()
    con.close()


def get_mijoz(mijoz_id):
    con = _con()
    r = con.execute("SELECT * FROM mijozlar WHERE id = ?", (mijoz_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def set_adres(mijoz_id, adres):
    con = _con()
    con.execute("UPDATE mijozlar SET adres = ? WHERE id = ?", ((adres or "").strip() or None, mijoz_id))
    con.commit()
    con.close()


def set_status(mijoz_id, status):
    if status not in ("faol", "nofaol", "sotuv", None):
        return
    con = _con()
    con.execute("UPDATE mijozlar SET status = ? WHERE id = ?", (status, mijoz_id))
    con.commit()
    con.close()


def mijozlar_by_name(ism):
    con = _con()
    rows = con.execute("SELECT * FROM mijozlar WHERE LOWER(TRIM(ism)) = LOWER(TRIM(?)) ORDER BY id",
                       (ism,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def all_customers():
    con = _con()
    rows = con.execute("SELECT id, ism, telefon FROM mijozlar ORDER BY id").fetchall()
    con.close()
    return [dict(r) for r in rows]


def similar_mijozlar(ism, threshold=0.8):
    """O'xshash mijozlarni topadi: imlo (Fathulla~Fatxulla), ism ichidagi so'z
    (Botir ~ 'Botir Lesachi') va qism (substring) bo'yicha."""
    from difflib import SequenceMatcher
    _HON = {"aka", "uka", "opa", "aya", "xon", "boy", "ota", "amaki", "amma", "jon"}

    def _nrm(s):
        s = (s or "").strip().lower()
        for ch in "'ʻ`’‘":
            s = s.replace(ch, "'")
        return " ".join(s.split())

    def _tok(s):
        return [w for w in _nrm(s).split() if len(w) >= 2 and w not in _HON]

    a = _nrm(ism)
    if not a:
        return []
    atoks = _tok(ism)
    a_first = atoks[0] if atoks else (a.split()[0] if a.split() else a)
    res = []
    for m in all_customers():
        b = _nrm(m["ism"])
        if not b or a == b:
            continue  # aniq mos kelganlar alohida ishlanadi
        btoks = _tok(m["ism"])
        b_first = btoks[0] if btoks else (b.split()[0] if b.split() else b)
        score = SequenceMatcher(None, a, b).ratio()
        # Qism (so'z chegarasida): "botir" <-> "botir lesachi"
        if len(a) >= 3 and (f" {a} " in f" {b} " or f" {b} " in f" {a} "):
            score = max(score, 0.95)
        # Birinchi ism mosligi
        if len(a_first) >= 3 and (a_first == b_first or a_first in btoks or b_first in atoks):
            score = max(score, 0.9)
        else:
            shared = set(atoks) & set(btoks)
            if shared and max(len(w) for w in shared) >= 4:
                score = max(score, 0.85)
        if score >= threshold:
            res.append((score, m))
    res.sort(key=lambda x: -x[0])
    return [m for _, m in res]


def delete_mijoz(mijoz_id):
    con = _con()
    ids = [r[0] for r in con.execute("SELECT id FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,)).fetchall()]
    for pid in ids:
        con.execute("DELETE FROM qaytarishlar WHERE partiya_id = ?", (pid,))
    con.execute("DELETE FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,))
    con.execute("DELETE FROM mijozlar WHERE id = ?", (mijoz_id,))
    con.commit()
    con.close()
    try:
        ombor_recalc()
    except Exception:
        pass


# ---------- Xodimlar / ruxsat ----------
def is_allowed(uid):
    """Botga kirish huquqi bormi (ega, admin yoki xodim)."""
    if uid in EXTRA_ADMINS:
        return True
    if uid in OLINGAN_XODIMLAR:
        return False
    if uid == OWNER_ID:
        return True
    con = _con()
    r = con.execute("SELECT 1 FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return r is not None


def is_admin(uid):
    if uid in EXTRA_ADMINS:
        return True
    if uid in OLINGAN_XODIMLAR:
        return False
    if uid == OWNER_ID:
        return True
    con = _con()
    r = con.execute("SELECT rol FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return bool(r) and r[0] == "admin"


def is_owner(uid):
    return uid == OWNER_ID


def get_xodim(uid):
    con = _con()
    r = con.execute("SELECT * FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    con.close()
    return dict(r) if r else None


def add_xodim(uid, ism=None, rol="xodim", qoshgan_id=None):
    """Yangi xodim/admin qo'shadi yoki mavjudini yangilaydi (rol/ism)."""
    if rol not in ("xodim", "admin", "aloqa", "koruvchi", "perech", "lyulka"):
        rol = "xodim"
    con = _con()
    ex = con.execute("SELECT id FROM xodimlar WHERE id = ?", (uid,)).fetchone()
    if ex:
        con.execute("UPDATE xodimlar SET ism = COALESCE(?, ism), rol = ? WHERE id = ?", (ism or None, rol, uid))
    else:
        con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?, ?, ?, ?, ?)",
                    (uid, ism or None, rol, qoshgan_id, now_tk().isoformat()))
    con.commit()
    con.close()


def remove_xodim(uid):
    """Egani hech qachon o'chirmaydi."""
    if uid == OWNER_ID:
        return False
    con = _con()
    con.execute("DELETE FROM xodimlar WHERE id = ?", (uid,))
    con.commit()
    con.close()
    return True


def all_xodimlar():
    con = _con()
    rows = con.execute("SELECT * FROM xodimlar ORDER BY (rol='admin') DESC, id").fetchall()
    con.close()
    return [dict(r) for r in rows]


def xodim_ids():
    """Eslatma yuboriladigan hamma ID (ega ham albatta). Umumiy hisob chiqarib tashlanadi."""
    con = _con()
    ids = [r[0] for r in con.execute("SELECT id FROM xodimlar WHERE id > 100000").fetchall()]
    con.close()
    if OWNER_ID not in ids:
        ids.append(OWNER_ID)
    return ids


# ---------- Partiyalar ----------
def find_or_create_zakaz(mijoz_id, mahsulot, con=None):
    """(mijoz, mahsulot) uchun mavjud zakazni topadi yoki yangi ochadi. zakaz_id qaytaradi."""
    own = con is None
    if own:
        con = _con()
    z = con.execute("SELECT id FROM zakazlar WHERE mijoz_id=? AND LOWER(TRIM(mahsulot))=LOWER(TRIM(?)) LIMIT 1",
                    (mijoz_id, mahsulot)).fetchone()
    if z:
        zid = z[0]
    else:
        zid = con.execute("INSERT INTO zakazlar (mijoz_id, mahsulot, jami_miqdor, yaratilgan) VALUES (?,?,0,?)",
                          (mijoz_id, mahsulot, now_tk().isoformat())).lastrowid
    if own:
        con.commit()
        con.close()
    return zid


def set_zakaz_total(zakaz_id, jami_miqdor):
    con = _con()
    con.execute("UPDATE zakazlar SET jami_miqdor=? WHERE id=?", (float(jami_miqdor or 0), zakaz_id))
    con.commit()
    con.close()


def get_zakaz(zakaz_id):
    con = _con()
    r = con.execute("SELECT * FROM zakazlar WHERE id=?", (zakaz_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def delete_zakaz(zakaz_id):
    """Zakaz va uning barcha chiqishlari (partiyalari) hamda qaytarishlarini o'chiradi."""
    con = _con()
    pids = [r[0] for r in con.execute("SELECT id FROM partiyalar WHERE zakaz_id=?", (zakaz_id,)).fetchall()]
    for pid in pids:
        con.execute("DELETE FROM qaytarishlar WHERE partiya_id=?", (pid,))
    con.execute("DELETE FROM partiyalar WHERE zakaz_id=?", (zakaz_id,))
    con.execute("DELETE FROM zakazlar WHERE id=?", (zakaz_id,))
    con.commit()
    con.close()


def next_raqam(mijoz_id):
    con = _con()
    r = con.execute("SELECT MAX(partiya_raqam) FROM partiyalar WHERE mijoz_id = ?", (mijoz_id,)).fetchone()
    con.close()
    return (r[0] or 0) + 1


def add_partiya(mijoz_id, mahsulot, miqdor, kunlik_narx, chiqgan_sana, zakaz_id=None, manzil=None,
                brov_kim=None, brov_miqdor=None, birlik=None):
    raqam = next_raqam(mijoz_id)
    brov_kim = (brov_kim or "").strip() or None
    if brov_kim and not brov_miqdor:
        brov_miqdor = miqdor          # soni aytilmasa — hammasi o'shandan
    if not brov_kim:
        brov_miqdor = None
    con = _con()
    # Bo'sh joy/registr farqi bilan shu nom allaqachon bo'lsa — o'sha mavjud yozuvga birlashtiramiz
    # (masalan "Balka 3m" -> mavjud "Balka 3 m"). Qavslar farqi saqlanadi.
    try:
        _k = "".join((mahsulot or "").lower().split())
        if _k:
            for _r in con.execute("SELECT mahsulot, COUNT(*) c FROM partiyalar GROUP BY mahsulot ORDER BY c DESC").fetchall():
                if "".join((_r["mahsulot"] or "").lower().split()) == _k:
                    mahsulot = _r["mahsulot"]
                    break
    except Exception:
        pass
    if zakaz_id is None:
        zakaz_id = find_or_create_zakaz(mijoz_id, mahsulot, con)
    cur = con.execute(
        """INSERT INTO partiyalar (mijoz_id, partiya_raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, yaratilgan, zakaz_id, manzil, brov_kim, brov_miqdor, birlik)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (mijoz_id, raqam, mahsulot, miqdor, kunlik_narx, chiqgan_sana, now_tk().isoformat(), zakaz_id,
         (manzil or None), brov_kim, brov_miqdor, (birlik or None)),
    )
    con.commit()
    pid = cur.lastrowid
    con.close()
    # Eski sanali chiqish qo'shilgan bo'lsa ham — qaytarishlarni sana bo'yicha
    # qayta taqsimlaymiz (hisob uzluksiz bo'lishi uchun)
    try:
        _fifo_qaytarish_tuzat(mijoz_id, mahsulot)
    except Exception:
        pass
    return pid, raqam


def get_partiya(mijoz_id, raqam):
    con = _con()
    r = con.execute("SELECT * FROM partiyalar WHERE mijoz_id = ? AND partiya_raqam = ?", (mijoz_id, raqam)).fetchone()
    con.close()
    return dict(r) if r else None


def get_partiya_by_id(partiya_id):
    con = _con()
    r = con.execute("SELECT * FROM partiyalar WHERE id = ?", (partiya_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def update_partiya(partiya_id, mahsulot, miqdor, kunlik_narx, chiqgan_sana, manzil=None,
                   brov_kim=None, brov_miqdor=None):
    brov_kim = (brov_kim or "").strip() or None
    if brov_kim and not brov_miqdor:
        brov_miqdor = miqdor
    if not brov_kim:
        brov_miqdor = None
    con = _con()
    con.execute(
        "UPDATE partiyalar SET mahsulot=?, miqdor=?, kunlik_narx=?, chiqgan_sana=?, manzil=?, brov_kim=?, brov_miqdor=? WHERE id=?",
        (mahsulot, miqdor, kunlik_narx, str(chiqgan_sana)[:10], (manzil or None), brov_kim, brov_miqdor, partiya_id),
    )
    con.commit()
    con.close()
    # Sana/son o'zgardi -> qaytarishlarni sana bo'yicha qayta taqsimlaymiz
    try:
        _p = get_partiya_by_id(partiya_id)
        if _p:
            _fifo_qaytarish_tuzat(_p["mijoz_id"], _p["mahsulot"])
    except Exception:
        pass


def partiyalar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM partiyalar WHERE mijoz_id = ? ORDER BY partiya_raqam", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def zakazlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM zakazlar WHERE mijoz_id = ? ORDER BY id", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def delete_partiya(partiya_id):
    con = _con()
    _row = con.execute("SELECT mijoz_id, mahsulot FROM partiyalar WHERE id=?", (partiya_id,)).fetchone()
    _mid = _row["mijoz_id"] if _row else None
    _mah = _row["mahsulot"] if _row else None
    con.execute("DELETE FROM qaytarishlar WHERE partiya_id = ?", (partiya_id,))
    con.execute("DELETE FROM partiyalar WHERE id = ?", (partiya_id,))
    con.commit()
    con.close()
    # Partiya o'chdi -> qolgan partiyalar uchun qaytarishlarni qayta taqsimlaymiz
    if _mid and _mah:
        try:
            _fifo_qaytarish_tuzat(_mid, _mah)
        except Exception:
            pass
    # Mahsulot o'chdi -> ombordagi 'ijarada' sonini qayta hisoblaymiz (omborga qaytadi)
    try:
        ombor_recalc()
    except Exception:
        pass


# ---------- Qaytarishlar ----------
def add_return(partiya_id, miqdor, qaytgan_sana):
    con = _con()
    cur = con.execute("INSERT INTO qaytarishlar (partiya_id, miqdor, qaytgan_sana) VALUES (?, ?, ?)",
                      (partiya_id, miqdor, qaytgan_sana))
    con.commit()
    rid = cur.lastrowid
    con.close()
    return rid


def delete_return(return_id):
    con = _con()
    con.execute("DELETE FROM qaytarishlar WHERE id = ?", (return_id,))
    con.commit()
    con.close()


def returns_for(partiya_id):
    con = _con()
    rows = con.execute("SELECT * FROM qaytarishlar WHERE partiya_id = ? ORDER BY id", (partiya_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- To'lovlar (predoplata) ----------
def add_tolov(mijoz_id, summa, sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO tolovlar (mijoz_id, summa, sana, izoh, yaratilgan) VALUES (?, ?, ?, ?, ?)",
                      (mijoz_id, summa, sana, izoh, now_tk().isoformat()))
    con.commit()
    tid = cur.lastrowid
    con.close()
    return tid


def delete_tolov(tolov_id):
    con = _con()
    con.execute("DELETE FROM tolovlar WHERE id = ?", (tolov_id,))
    con.commit()
    con.close()


def tolovlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM tolovlar WHERE mijoz_id = ? ORDER BY id DESC", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def jami_tolov(mijoz_id):
    con = _con()
    r = con.execute("SELECT COALESCE(SUM(summa),0) FROM tolovlar WHERE mijoz_id = ?", (mijoz_id,)).fetchone()
    con.close()
    return r[0] or 0.0


def add_qoshimcha(mijoz_id, tur, summa, sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO qoshimcha (mijoz_id, tur, summa, sana, izoh, yaratilgan) VALUES (?, ?, ?, ?, ?, ?)",
                      (mijoz_id, tur, summa, sana, izoh, now_tk().isoformat()))
    con.commit()
    qid = cur.lastrowid
    con.close()
    return qid


def delete_qoshimcha(qid):
    con = _con()
    con.execute("DELETE FROM qoshimcha WHERE id = ?", (qid,))
    con.commit()
    con.close()


def qoshimcha_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM qoshimcha WHERE mijoz_id = ? ORDER BY id DESC", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Eslatmalar (to'lov va'dasi) ----------
def add_eslatma(mijoz_id, vada_sana, izoh=None):
    con = _con()
    cur = con.execute("INSERT INTO eslatmalar (mijoz_id, vada_sana, izoh, yuborildi, yaratilgan) VALUES (?, ?, ?, 0, ?)",
                      (mijoz_id, str(vada_sana)[:10], izoh, now_tk().isoformat()))
    con.commit()
    eid = cur.lastrowid
    con.close()
    return eid


def delete_eslatma(eid):
    con = _con()
    con.execute("DELETE FROM eslatmalar WHERE id = ?", (eid,))
    con.commit()
    con.close()


def eslatmalar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM eslatmalar WHERE mijoz_id = ? ORDER BY vada_sana", (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def due_eslatmalar():
    """Va'da kuni kelgan (11:00 dan keyin) va hali yuborilmagan eslatmalar."""
    con = _con()
    rows = con.execute("SELECT * FROM eslatmalar WHERE COALESCE(yuborildi,0) = 0").fetchall()
    con.close()
    now = now_tk()
    today = now.date().isoformat()
    out = []
    for r in rows:
        vs = str(r["vada_sana"])[:10]
        if vs < today or (vs == today and now.hour >= 11):
            out.append(dict(r))
    return out


def mark_eslatma_sent(eid):
    con = _con()
    con.execute("UPDATE eslatmalar SET yuborildi = 1 WHERE id = ?", (eid,))
    con.commit()
    con.close()


def daily_rate(mijoz_id, today=None):
    """Mijozning hozirgi bir kunlik ijara narxi (qolgan × kunlik_narx yig'indisi)."""
    total = 0.0
    for p in partiyalar_of(mijoz_id):
        h = partiya_hisob(p, today)
        if h["qolgan"] > 0:
            total += h["qolgan"] * p["kunlik_narx"]
    return total


# ---------- Hisob-kitob ----------
def _billable_days(d0, dend):
    return max(0, (dend - d0).days - 1)


def _pdate(s):
    return date.fromisoformat(str(s)[:10])


def partiya_hisob(p, today=None, kesim=False):
    today = today or today_tk()
    issue = _pdate(p["chiqgan_sana"])
    daily = p["kunlik_narx"]
    narx = 0.0
    qaytgan = 0.0
    rets = returns_for(p["id"])
    if kesim:
        kes = str(today)[:10]
        rets = [r for r in rets if str(r["qaytgan_sana"])[:10] <= kes]
    rets_sorted = sorted(rets, key=lambda r: str(r["qaytgan_sana"])[:10])
    qaytgan_bill = 0.0
    for r in rets_sorted:
        cap = p["miqdor"] - qaytgan_bill
        bill_qty = r["miqdor"] if r["miqdor"] < cap else cap
        if bill_qty < 0:
            bill_qty = 0.0
        narx += bill_qty * daily * _billable_days(issue, _pdate(r["qaytgan_sana"]))
        qaytgan_bill += bill_qty
        qaytgan += r["miqdor"]
    qolgan_haqiqiy = p["miqdor"] - qaytgan
    qolgan = qolgan_haqiqiy if qolgan_haqiqiy > 0 else 0.0
    ortiqcha = (qaytgan - p["miqdor"]) if qaytgan > p["miqdor"] else 0.0
    kunlar = 0
    if qolgan > 0:
        kunlar = _billable_days(issue, today)
        narx += qolgan * daily * kunlar
    return {
        "id": p["id"], "partiya_raqam": p["partiya_raqam"], "mahsulot": p["mahsulot"],
        "miqdor": p["miqdor"], "qolgan": qolgan, "kunlik_narx": daily,
        "chiqgan_sana": str(p["chiqgan_sana"])[:10], "kunlar": kunlar, "narx": narx,
        "birlik": (p.get("birlik") if isinstance(p, dict) else None) or tovar_birlik(p["mahsulot"]),
        "qaytgan": qaytgan, "ortiqcha": ortiqcha,
        "qaytarishlar": [{"id": r["id"], "miqdor": r["miqdor"], "qaytgan_sana": str(r["qaytgan_sana"])[:10]} for r in rets],
    }


def mijoz_detail(mijoz_id, today=None, kesim=False):
    """kesim=True bo'lsa — o'sha sanadagi holat (keyingi harakatlar hisobga olinmaydi)."""
    today = today or today_tk()
    m = get_mijoz(mijoz_id)
    if not m:
        return None
    kes = str(today)[:10] if kesim else None
    raw = partiyalar_of(mijoz_id)
    if kes:
        raw = [p for p in raw if str(p["chiqgan_sana"])[:10] <= kes]
    ps = []
    for p in raw:
        h = partiya_hisob(p, today, kesim=kesim)
        h["zakaz_id"] = p.get("zakaz_id")
        h["manzil"] = p.get("manzil")
        h["brov_kim"] = p.get("brov_kim")
        h["brov_miqdor"] = p.get("brov_miqdor")
        ps.append(h)
    hisoblangan = sum(x["narx"] for x in ps)
    tolovlar_l = tolovlar_of(mijoz_id)
    qo = qoshimcha_of(mijoz_id)
    if kes:
        tolovlar_l = [t for t in tolovlar_l if str(t["sana"])[:10] <= kes]
        qo = [q for q in qo if str(q["sana"])[:10] <= kes]
    tolangan = sum(t["summa"] for t in tolovlar_l)
    yolkira = sum(x["summa"] for x in qo if x["tur"] == "yolkira")
    remont = sum(x["summa"] for x in qo if x["tur"] == "remont")

    # 2 qavatli guruh: zakaz (mahsulot bo'yicha jami) -> ichida chiqishlar
    zmap = {}
    for z in zakazlar_of(mijoz_id):
        zmap[z["id"]] = {
            "id": z["id"], "mahsulot": z["mahsulot"], "jami_miqdor": z["jami_miqdor"],
            "chiqishlar": [], "chiqdi": 0.0, "qolgan": 0.0, "narx": 0.0,
        }
    for h in ps:
        g = zmap.get(h.get("zakaz_id"))
        if not g:
            continue
        g["chiqishlar"].append(h)
        g["chiqdi"] += h["miqdor"]
        g["qolgan"] += h["qolgan"]
        g["narx"] += h["narx"]
    zakazlar_list = []
    for g in zmap.values():
        if not g["chiqishlar"] and (g["jami_miqdor"] or 0) <= 0:
            continue
        g["chiqishlar"].sort(key=lambda x: x["partiya_raqam"])
        g["qoldi"] = max(0.0, (g["jami_miqdor"] or 0) - g["chiqdi"])  # hali chiqarilmagan
        zakazlar_list.append(g)
    zakazlar_list.sort(key=lambda x: (x["mahsulot"] or "").lower())

    # Yetkazmalar: bir kunda chiqqan mahsulotlar = bitta karta (nakladnoy)
    deliv = {}
    for h in ps:
        key = h["chiqgan_sana"][:10]
        g = deliv.get(key)
        if not g:
            g = {"sana": key, "items": [], "jami_narx": 0.0, "jami_dona": 0.0, "qolgan_dona": 0.0}
            deliv[key] = g
        g["items"].append(h)
        g["jami_narx"] += h["narx"]
        g["jami_dona"] += h["miqdor"]
        g["qolgan_dona"] += h["qolgan"]
    for g in deliv.values():
        g["items"].sort(key=lambda x: x["partiya_raqam"])
    yetkazmalar = sorted(deliv.values(), key=lambda x: x["sana"], reverse=True)

    # Qolgan mahsulotlar (mahsulot bo'yicha jamlab)
    qmap = {}
    for h in ps:
        if h["qolgan"] == 0:
            continue          # minus bo'lsa ham ko'rsatamiz (ortiqcha qaytgan)
        key = (h["mahsulot"] or "").strip().lower()
        g = qmap.setdefault(key, {"mahsulot": h["mahsulot"], "qolgan": 0.0, "narx": 0.0,
                                  "birlik": h.get("birlik") or "ta", "manzillar": set()})
        g["qolgan"] += h["qolgan"]
        g["narx"] += h["narx"]
        if h.get("manzil"):
            g["manzillar"].add(h["manzil"])
    qolganlar = []
    for g in qmap.values():
        qolganlar.append({"mahsulot": g["mahsulot"], "qolgan": g["qolgan"], "narx": g["narx"],
                          "birlik": g.get("birlik") or "ta", "manzillar": sorted(g["manzillar"])})
    qolganlar = [q for q in qolganlar if abs(q["qolgan"]) > 1e-9]
    qolganlar.sort(key=lambda x: -x["qolgan"])

    # Qaytarishlar: bir kunda qaytgan mahsulotlar = bitta yozuv
    rgr = {}
    for h in ps:
        for r in h.get("qaytarishlar", []):
            key = r["qaytgan_sana"][:10]
            g = rgr.get(key)
            if not g:
                g = {"sana": key, "items": []}
                rgr[key] = g
            g["items"].append({
                "mahsulot": h["mahsulot"], "miqdor": r["miqdor"],
                "partiya_raqam": h["partiya_raqam"], "partiya_id": h["id"], "return_id": r["id"], "manzil": h.get("manzil"),
                "brov_kim": h.get("brov_kim"), "birlik": h.get("birlik"),
            })
    qaytarishlar_guruh = sorted(rgr.values(), key=lambda x: x["sana"], reverse=True)

    # Manzillar (ob'ektlar): qaysi tovar qaysi manzilda — faqat qolgani bor bo'lganlar
    mgr = {}
    for h in ps:
        if h["qolgan"] <= 0:
            continue
        key = (h.get("manzil") or "").strip() or "Manzil belgilanmagan"
        g = mgr.get(key)
        if not g:
            g = {"manzil": key, "items": [], "jami_narx": 0.0, "qolgan_dona": 0.0}
            mgr[key] = g
        g["items"].append(h)
        g["jami_narx"] += h["narx"]
        g["qolgan_dona"] += h["qolgan"]
    for g in mgr.values():
        g["items"].sort(key=lambda x: (x["mahsulot"] or "").lower())
    manzillar = sorted(mgr.values(), key=lambda x: (x["manzil"] == "Manzil belgilanmagan", x["manzil"].lower()))

    # Brovdan olinganlar: kimdan qaysi tovardan qancha
    bgr = {}
    for h in ps:
        kim = (h.get("brov_kim") or "").strip()
        bm = float(h.get("brov_miqdor") or 0)
        if not kim or bm <= 0:
            continue
        g = bgr.setdefault(kim, {"kim": kim, "items": [], "jami": 0.0, "jami_kunlik": 0.0})
        _kn = float(h.get("kunlik_narx") or 0)
        # Mijoz qaytarsa — brovdan olingan ulush ham qaytgan hisoblanadi (hali mijozda qolgani)
        _aktiv = min(bm, max(0.0, float(h.get("qolgan") or 0)))
        g["items"].append({"mahsulot": h["mahsulot"], "miqdor": bm,
                           "partiya_raqam": h["partiya_raqam"], "qolgan": _aktiv,
                           "narx": _kn, "kunlik": round(_aktiv * _kn)})
        g["jami"] += bm
        g["jami_kunlik"] += _aktiv * _kn
    for g in bgr.values():
        g["items"].sort(key=lambda x: (x["mahsulot"] or "").lower())
    brovdan = sorted(bgr.values(), key=lambda x: x["kim"].lower())

    # Qarz manbasi: Bizdan + har brov egasi (mijoz kartasida ajratib ko'rsatish uchun)
    _src = {}
    for h in ps:
        _narx = float(h.get("narx") or 0)
        _miq = float(h.get("miqdor") or 0)
        _bm = float(h.get("brov_miqdor") or 0)
        _kim = (h.get("brov_kim") or "").strip()
        if _kim and _bm > 0 and _miq > 0:
            _brovr = _narx * (min(_bm, _miq) / _miq)
            _src[_kim] = _src.get(_kim, 0.0) + _brovr
            _src[""] = _src.get("", 0.0) + (_narx - _brovr)
        else:
            _src[""] = _src.get("", 0.0) + _narx
    _src[""] = _src.get("", 0.0) + yolkira + remont
    _gross = sum(_src.values())
    if _gross > 0 and tolangan:
        for _k in list(_src):
            _src[_k] -= tolangan * (_src[_k] / _gross)
    qarz_manba = []
    if round(_src.get("", 0)) != 0:
        qarz_manba.append({"kim": "Bizdan", "brov": False, "summa": round(_src.get("", 0))})
    for _k, _v in sorted(((k, v) for k, v in _src.items() if k), key=lambda x: -x[1]):
        if round(_v) != 0:
            qarz_manba.append({"kim": _k, "brov": True, "summa": round(_v)})

    jami_qolgan_ = sum(x["qolgan"] for x in ps)
    _st = m.get("status")
    if _st != "sotuv":  # 'sotuv' qo'lda qo'yiladi, avtomat o'zgarmaydi
        _st = "faol" if jami_qolgan_ > 0 else ("nofaol" if ps else _st)

    return {
        "id": mijoz_id, "mijoz": m["ism"], "telefon": m["telefon"], "adres": m.get("adres"),
        "telefonlar": phone_list(m["telefon"]),
        "status": _st,
        "tolov_turi": m.get("tolov_turi"),
        "bolim": (m.get("bolim") or "ijara"),
        "token": m.get("token"),
        "lat": m.get("lat"), "lon": m.get("lon"),
        "partiyalar": ps,
        "zakazlar": zakazlar_list,
        "yetkazmalar": yetkazmalar,
        "manzillar": manzillar,
        "qolganlar": qolganlar,
        "brovdan": brovdan,
        "brovlar": brov_list(mijoz_id),
        "qaydlar": qaydlar_of(mijoz_id),
        "qayd": get_qayd(mijoz_id),
        "qaytarishlar_guruh": qaytarishlar_guruh,
        "jami": hisoblangan,
        "hisoblangan": hisoblangan,
        "yolkira": yolkira,
        "remont": remont,
        "tolangan": tolangan,
        "qolgan_qarz": hisoblangan + yolkira + remont - tolangan,
        "tolovlar": tolovlar_l,
        "kesim_sana": kes,
        "qoshimcha": qo,
        "eslatmalar": eslatmalar_of(mijoz_id),
        "jami_qolgan": sum(x["qolgan"] for x in ps),
        "kunlik": round(sum((x.get("qolgan", 0) or 0) * (x.get("kunlik_narx", 0) or 0) for x in ps)),
        "qarz_manba": qarz_manba,
    }


def mijozlar(today=None, bolim=None, arxiv=None):
    """bolim: 'ijara' | 'sotuv' | None (hammasi)"""
    today = today or today_tk()
    con = _con()
    if bolim:
        b = "sotuv" if str(bolim).lower().startswith("sot") else "ijara"
        if b == "ijara":
            ids = [r[0] for r in con.execute(
                "SELECT id FROM mijozlar WHERE bolim IS NULL OR bolim='' OR bolim='ijara' ORDER BY id").fetchall()]
        else:
            ids = [r[0] for r in con.execute("SELECT id FROM mijozlar WHERE bolim='sotuv' ORDER BY id").fetchall()]
    else:
        ids = [r[0] for r in con.execute("SELECT id FROM mijozlar ORDER BY id").fetchall()]
    con.close()
    res = []
    try:
        _tday = today if isinstance(today, date) else date.fromisoformat(str(today)[:10])
    except Exception:
        _tday = today_tk()
    for mid in ids:
        # Bitta mijozda nosozlik bo'lsa — butun hisobot to'xtamasin, shu mijoz o'tkazib yuboriladi.
        try:
            d = mijoz_detail(mid, today)
            if not d:
                continue
            _arxiv = (d["qolgan_qarz"] == 0 and d["jami_qolgan"] == 0)
            _kesimlar = [str(p.get("kesim_sana"))[:10] for p in d["partiyalar"]
                         if p.get("kesim_sana") and (p.get("qolgan") or 0) > 0]
            # Oxirgi pul olingan sana (faqat musbat to'lov — qarz qo'shilishi emas)
            _tol = [str(t["sana"])[:10] for t in d.get("tolovlar", []) if (t.get("summa") or 0) > 0]
            oxirgi_tolov = max(_tol) if _tol else None
            # Kutilgan kun: oxirgi to'lovdan beri; pul umuman kiritilmagan bo'lsa —
            # eng birinchi harakat (tovar chiqishi / qo'shimcha / qarz yozuvi) kunidan.
            _ref = oxirgi_tolov
            if not _ref:
                _kunlar = []
                for p in d.get("partiyalar", []):
                    if p.get("chiqgan_sana"):
                        _kunlar.append(str(p["chiqgan_sana"])[:10])
                for q in d.get("qoshimcha", []):
                    if q.get("sana"):
                        _kunlar.append(str(q["sana"])[:10])
                for t in d.get("tolovlar", []):
                    if t.get("sana"):
                        _kunlar.append(str(t["sana"])[:10])
                _ref = min(_kunlar) if _kunlar else None
            kutilgan_kun = None
            if _ref:
                try:
                    kutilgan_kun = (_tday - date.fromisoformat(_ref)).days
                    if kutilgan_kun < 0:
                        kutilgan_kun = 0
                except Exception:
                    kutilgan_kun = None
            res.append({
                "id": mid, "mijoz": d["mijoz"], "telefon": d["telefon"], "status": d["status"],
                "adres": d.get("adres"), "tolov_turi": d.get("tolov_turi"),
                "jami": d["jami"], "tolangan": d["tolangan"], "qolgan_qarz": d["qolgan_qarz"],
                "jami_qolgan": d["jami_qolgan"],
                "partiya_soni": len(d["partiyalar"]),
                "arxiv": _arxiv,
                "yopilgan": bool(_kesimlar),
                "kesim_sana": (min(_kesimlar) if _kesimlar else None),
                "oxirgi_tolov": oxirgi_tolov,
                "kutilgan_kun": kutilgan_kun,
            })
        except Exception:
            import logging
            logging.getLogger("db").exception("mijozlar: #%s o'tkazildi", mid)
            continue
    if arxiv is True:
        res = [x for x in res if x["arxiv"]]
    elif arxiv is False:
        res = [x for x in res if not x["arxiv"]]
    res.sort(key=lambda x: -x["qolgan_qarz"])
    return res


def kunlik(sana=None):
    """Berilgan kun (default bugun) bo'yicha chiqqan va qaytgan mollar."""
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con()
    prows = con.execute(
        """SELECT p.partiya_raqam, p.mahsulot, p.miqdor, p.kunlik_narx, m.ism AS mijoz
           FROM partiyalar p JOIN mijozlar m ON m.id = p.mijoz_id
           WHERE substr(p.chiqgan_sana,1,10) = ? ORDER BY m.ism""",
        (sana,)).fetchall()
    rrows = con.execute(
        """SELECT q.miqdor, p.mahsulot, m.ism AS mijoz
           FROM qaytarishlar q JOIN partiyalar p ON p.id = q.partiya_id
           JOIN mijozlar m ON m.id = p.mijoz_id
           WHERE substr(q.qaytgan_sana,1,10) = ? ORDER BY m.ism""",
        (sana,)).fetchall()
    con.close()
    return {
        "sana": sana,
        "chiqish": [dict(r) for r in prows],
        "qaytish": [dict(r) for r in rrows],
    }


# ---------- Gemini (AI) sarfini kuzatish ----------
def log_usage(model, in_tok, out_tok):
    try:
        con = _con()
        con.execute("INSERT INTO api_usage (sana, model, in_tok, out_tok) VALUES (?, ?, ?, ?)",
                    (today_tk().isoformat(), model or "", int(in_tok or 0), int(out_tok or 0)))
        con.commit()
        con.close()
    except Exception:
        pass


def oylik_sarf(oy=None):
    oy = oy or now_tk().strftime("%Y-%m")
    con = _con()
    r = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(in_tok),0), COALESCE(SUM(out_tok),0) FROM api_usage WHERE substr(sana,1,7)=?",
        (oy,)).fetchone()
    con.close()
    return {"oy": oy, "req": r[0] or 0, "in_tok": r[1] or 0, "out_tok": r[2] or 0}


# ---------- Sozlamalar ----------
def get_sozlama(kalit, default=None):
    con = _con()
    r = con.execute("SELECT qiymat FROM sozlamalar WHERE kalit = ?", (kalit,)).fetchone()
    con.close()
    return r[0] if r else default


def set_sozlama(kalit, qiymat):
    con = _con()
    if con.execute("SELECT 1 FROM sozlamalar WHERE kalit = ?", (kalit,)).fetchone():
        con.execute("UPDATE sozlamalar SET qiymat = ? WHERE kalit = ?", (str(qiymat), kalit))
    else:
        con.execute("INSERT INTO sozlamalar (kalit, qiymat) VALUES (?, ?)", (kalit, str(qiymat)))
    con.commit()
    con.close()


def get_limit_kun():
    """Pul yig'ish chegarasi — qarz necha kunlik ijaraga tenglashsa eslatiladi."""
    v = get_sozlama("limit_kun")
    if v is None:
        try:
            return int(os.getenv("LIMIT_KUN", "15"))
        except Exception:
            return 15
    try:
        return int(v)
    except Exception:
        return 15


def set_limit_kun(n):
    set_sozlama("limit_kun", int(n))


# ---------- Qarzdorlar (pul yig'ish) ----------
def set_yig_sana(mijoz_id, sana):
    con = _con()
    con.execute("UPDATE mijozlar SET yig_sana = ? WHERE id = ?", (str(sana)[:10] if sana else None, mijoz_id))
    con.commit()
    con.close()


def qarzdorlar(limit_kun=None, today=None, bolim=None):
    """Qarzi bor mijozlar. Har biriga: qarz, kunlik ijara, qarz necha kunlik ijaraga teng,
    va chegaradan oshgani (over) belgisi. Chegaradan oshganlar birinchi, qarz kattaligi bo'yicha."""
    limit_kun = get_limit_kun() if limit_kun is None else limit_kun
    today = today or today_tk()
    con = _con()
    if bolim:
        _b = "sotuv" if str(bolim).lower().startswith("sot") else "ijara"
        if _b == "ijara":
            rows = con.execute("SELECT id, yig_sana FROM mijozlar WHERE bolim IS NULL OR bolim='' OR bolim='ijara' ORDER BY id").fetchall()
        else:
            rows = con.execute("SELECT id, yig_sana FROM mijozlar WHERE bolim='sotuv' ORDER BY id").fetchall()
    else:
        rows = con.execute("SELECT id, yig_sana FROM mijozlar ORDER BY id").fetchall()
    con.close()
    out = []
    for row in rows:
        mid = row["id"]
        d = mijoz_detail(mid, today)
        qarz = d["qolgan_qarz"]
        if qarz <= 0:
            continue
        rate = daily_rate(mid, today)          # hozirgi kunlik ijara
        kun = (qarz / rate) if rate > 0 else None   # None = rental yo'q, lekin qarz bor
        over = (kun is None) or (kun >= limit_kun)
        out.append({
            "id": mid, "ism": d["mijoz"], "telefon": d["telefon"], "status": d["status"],
            "qarz": qarz, "rate": rate, "kun": kun, "over": over,
            "yig_sana": row["yig_sana"], "jami_qolgan": d["jami_qolgan"],
        })
    out.sort(key=lambda x: (not x["over"], -(x["kun"] if x["kun"] is not None else 1e9), -x["qarz"]))
    return out


# ================= OMBOR (ostatka) =================
def _ombor_norm(s):
    """Nom mosligini tekshirish uchun: qavs ichini olib, faqat harf/raqam/nuqta, kichik harf."""
    s = (s or "").lower()
    out, depth = [], 0
    for ch in s:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(ch for ch in "".join(out) if ch.isalnum() or ch == '.')


def _ombor_slug(s):
    r = []
    for ch in (s or "").lower():
        r.append(ch if ch.isalnum() else '-')
    return "".join(r).strip('-') or "tovar"


def ombor_list():
    con = _con()
    rows = con.execute("SELECT id, name, total, out_qty FROM ombor_mahsulot ORDER BY sort_order, name").fetchall()
    con.close()
    return [{"id": r["id"], "name": r["name"], "total": r["total"], "out": r["out_qty"],
             "omborda": r["total"] - r["out_qty"]} for r in rows]


def ombor_by_name(nom):
    key = _ombor_norm(nom)
    if not key:
        return None
    con = _con()
    rows = con.execute("SELECT id, name FROM ombor_mahsulot").fetchall()
    con.close()
    for r in rows:
        if _ombor_norm(r["name"]) == key:
            return r["id"]
    return None


def ombor_move(pid, tur, miqdor, izoh=None):
    """Qo'lda harakat (guard bilan). tur: out/ret/add/writeoff."""
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return {"ok": False, "xato": "Miqdor noto'g'ri"}
    if tur not in ("out", "ret", "add", "writeoff"):
        return {"ok": False, "xato": "tur"}
    con = _con()
    r = con.execute("SELECT total, out_qty, name FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "topilmadi"}
    total, out, name = r["total"], r["out_qty"], r["name"]
    if tur == "out":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        out += miqdor
    elif tur == "ret":
        if miqdor > out:
            con.close(); return {"ok": False, "xato": "Arendadagidan ko'p"}
        out -= miqdor
    elif tur == "add":
        total += miqdor
    elif tur == "writeoff":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        total -= miqdor
    con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (total, out, pid))
    ombor = total - out
    _cur = con.execute("INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, izoh, ts) VALUES (?,?,?,?,?,?,?)",
                (pid, name, tur, miqdor, ombor, (izoh or None), now_tk().isoformat()))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": out, "omborda": ombor}


def ombor_apply_by_name(nom, tur, miqdor):
    """Ijaradan avtomat chaqiriladi: nom bo'yicha topib out +/- qiladi. Ijarani bloklamaydi."""
    pid = ombor_by_name(nom)
    if not pid:
        return (False, None)
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return (False, None)
    con = _con()
    r = con.execute("SELECT total, out_qty, name FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    total, out, name = r["total"], r["out_qty"], r["name"]
    if tur == "out":
        out += miqdor
    elif tur == "ret":
        out = max(0, out - miqdor)
    else:
        con.close()
        return (False, None)
    con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (out, pid))
    ombor = total - out
    con.execute("INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, ts) VALUES (?,?,?,?,?,?)",
                (pid, name, "ij_" + tur, miqdor, ombor, now_tk().isoformat()))
    con.commit()
    con.close()
    return (True, name)


def ombor_set_total(pid, total):
    total = max(0, int(round(float(total or 0))))
    con = _con()
    r = con.execute("SELECT out_qty FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if not r:
        con.close(); return {"ok": False, "xato": "topilmadi"}
    out = min(r["out_qty"], total)
    con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (total, out, pid))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "total": total, "out": out, "omborda": total - out}


def ombor_add(name, total=0):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "xato": "nom"}
    total = max(0, int(round(float(total or 0))))
    con = _con()
    n = con.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM ombor_mahsulot").fetchone()[0]
    pid = _ombor_slug(name) + "-" + str(int(now_tk().timestamp()))
    con.execute("INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order) VALUES (?,?,?,0,?)",
                (pid, name, total, n))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": 0, "omborda": total}


def ombor_delete(pid):
    con = _con()
    con.execute("DELETE FROM ombor_tarix WHERE mahsulot_id=?", (pid,))
    con.execute("DELETE FROM ombor_mahsulot WHERE id=?", (pid,))
    con.commit()
    con.close()


def ombor_rename(pid, name):
    name = (name or "").strip()
    if not name:
        return {"ok": False, "xato": "nom"}
    con = _con()
    con.execute("UPDATE ombor_mahsulot SET name=? WHERE id=?", (name, pid))
    con.execute("UPDATE ombor_tarix SET mahsulot_nom=? WHERE mahsulot_id=?", (name, pid))
    con.commit()
    con.close()
    return {"ok": True}


def ombor_history(pid=None, limit=200):
    con = _con()
    if pid:
        rows = con.execute("SELECT * FROM ombor_tarix WHERE mahsulot_id=? ORDER BY id DESC LIMIT ?", (pid, limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM ombor_tarix ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def ombor_names(bolim=None):
    con = _con()
    if bolim:
        rows = con.execute("SELECT name FROM ombor_mahsulot WHERE bolim=? ORDER BY sort_order, name", (_bl(bolim),)).fetchall()
    else:
        rows = con.execute("SELECT name FROM ombor_mahsulot ORDER BY sort_order, name").fetchall()
    con.close()
    return [r["name"] for r in rows]


def ombor_match_name(nom, cutoff=0.62):
    """Nomni ombordagi eng yaqin tovarga moslaydi.
    Qaytaradi: (to'g'ri_nom, aniqmi). Topilmasa (None, False)."""
    import difflib
    s = (nom or "").strip()
    if not s:
        return (None, False)
    pid = ombor_by_name(s)
    names = ombor_names()
    if pid:
        for n in names:
            if _ombor_norm(n) == _ombor_norm(s):
                return (n, True)
    if not names:
        return (None, False)
    key = _ombor_norm(s)
    norm_map = {_ombor_norm(n): n for n in names}
    # 1) ichma-ich (masalan "lesa 80" ~ "lesa")
    for k, n in norm_map.items():
        if k and (k in key or key in k) and abs(len(k) - len(key)) <= 4:
            return (n, False)
    # 2) imloviy yaqinlik
    best = difflib.get_close_matches(key, list(norm_map.keys()), n=1, cutoff=cutoff)
    if best:
        return (norm_map[best[0]], False)
    return (None, False)


# ================= BROVDAN (boshqadan olib turilgan) =================
def brov_add(kim, mahsulot, miqdor, sana=None, izoh=None, mijoz_id=None, kunlik_narx=0):
    kim = (kim or "").strip()
    mahsulot = (mahsulot or "").strip()
    try:
        miqdor = float(miqdor)
    except Exception:
        miqdor = 0
    if not kim or not mahsulot or miqdor <= 0:
        return {"ok": False, "xato": "Kim, mahsulot va soni kerak"}
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con()
    try:
        kunlik_narx = float(kunlik_narx or 0)
    except Exception:
        kunlik_narx = 0
    cur = con.execute("INSERT INTO brovlar (kim, mahsulot, miqdor, sana, izoh, yaratilgan, mijoz_id, kunlik_narx) VALUES (?,?,?,?,?,?,?,?)",
                      (kim, mahsulot, miqdor, sana, (izoh or None), now_tk().isoformat(), mijoz_id, kunlik_narx))
    con.commit()
    bid = cur.lastrowid
    con.close()
    return {"ok": True, "id": bid}


def brov_return(brov_id, miqdor, sana=None):
    try:
        miqdor = float(miqdor)
    except Exception:
        miqdor = 0
    if miqdor <= 0:
        return {"ok": False, "xato": "Soni noto'g'ri"}
    con = _con()
    r = con.execute("SELECT miqdor FROM brovlar WHERE id=?", (brov_id,)).fetchone()
    if not r:
        con.close(); return {"ok": False, "xato": "Topilmadi"}
    q = con.execute("SELECT COALESCE(SUM(miqdor),0) FROM brov_qaytarish WHERE brov_id=?", (brov_id,)).fetchone()[0]
    qolgan = float(r[0]) - float(q or 0)
    if miqdor > qolgan:
        miqdor = qolgan
    if miqdor <= 0:
        con.close(); return {"ok": False, "xato": "Hammasi qaytarilgan"}
    con.execute("INSERT INTO brov_qaytarish (brov_id, miqdor, sana) VALUES (?,?,?)",
                (brov_id, miqdor, str(sana or today_tk().isoformat())[:10]))
    con.commit()
    con.close()
    return {"ok": True, "miqdor": miqdor}


def brov_delete(brov_id):
    con = _con()
    con.execute("DELETE FROM brov_qaytarish WHERE brov_id=?", (brov_id,))
    con.execute("DELETE FROM brovlar WHERE id=?", (brov_id,))
    con.commit()
    con.close()


def brov_ret_delete(ret_id):
    con = _con()
    con.execute("DELETE FROM brov_qaytarish WHERE id=?", (ret_id,))
    con.commit()
    con.close()


def brov_list(mijoz_id=None):
    """Kimdan qancha olingan / qaytarilgan / qolgan — odam bo'yicha guruh."""
    con = _con()
    if mijoz_id is None:
        rows = con.execute("SELECT * FROM brovlar ORDER BY sana DESC, id DESC").fetchall()
    else:
        rows = con.execute("SELECT * FROM brovlar WHERE mijoz_id=? ORDER BY sana DESC, id DESC",
                           (mijoz_id,)).fetchall()
    rets = con.execute("SELECT * FROM brov_qaytarish ORDER BY id").fetchall()
    con.close()
    rmap = {}
    for r in rets:
        rmap.setdefault(r["brov_id"], []).append(dict(r))
    bugun = today_tk()
    gr = {}
    for b in rows:
        b = dict(b)
        rets_b = rmap.get(b["id"], [])
        qaytgan = sum(x["miqdor"] for x in rets_b)
        b["qaytgan"] = qaytgan
        b["qolgan"] = max(0.0, float(b["miqdor"]) - qaytgan)
        b["qaytarishlar"] = rets_b
        # Pul: har qism o'z kuni bo'yicha (chiqgan va qaytgan kun hisobmas)
        narx = float(b.get("kunlik_narx") or 0)
        summa, kunlar = 0.0, 0
        if narx > 0:
            try:
                d0 = date.fromisoformat(str(b["sana"])[:10])
                for rr in rets_b:
                    dr = date.fromisoformat(str(rr["sana"])[:10])
                    k = max(0, (dr - d0).days - 1)
                    summa += narx * float(rr["miqdor"]) * k
                kq = max(0, (bugun - d0).days - 1)
                summa += narx * b["qolgan"] * kq
                kunlar = kq
            except Exception:
                pass
        b["kunlar"] = kunlar
        b["summa"] = summa
        g = gr.setdefault(b["kim"], {"kim": b["kim"], "items": [], "jami": 0.0, "qolgan": 0.0, "summa": 0.0})
        g["items"].append(b)
        g["jami"] += float(b["miqdor"])
        g["qolgan"] += b["qolgan"]
        g["summa"] += summa
    out = sorted(gr.values(), key=lambda x: (-x["qolgan"], x["kim"].lower()))
    return out


# ---------- Qaydlar (o'zimiz uchun izoh) ----------
def qayd_add(mijoz_id, matn, sana=None):
    matn = (matn or "").strip()
    if not matn:
        return {"ok": False, "xato": "Matn bo'sh"}
    con = _con()
    con.execute("INSERT INTO qaydlar (mijoz_id, matn, sana, yaratilgan) VALUES (?,?,?,?)",
                (mijoz_id, matn, str(sana or today_tk().isoformat())[:10], now_tk().isoformat()))
    con.commit()
    con.close()
    return {"ok": True}


def qayd_delete(qid):
    con = _con()
    con.execute("DELETE FROM qaydlar WHERE id=?", (qid,))
    con.commit()
    con.close()


def qaydlar_of(mijoz_id):
    con = _con()
    rows = con.execute("SELECT * FROM qaydlar WHERE mijoz_id=? ORDER BY sana DESC, id DESC",
                       (mijoz_id,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Nom to'g'rilash / ombor qayta hisoblash ----------
def rename_mahsulot(eski, yangi):
    """Barcha partiyalarda mahsulot nomini almashtiradi (nom normalizatsiyasi bo'yicha)."""
    eski_n = _ombor_norm(eski)
    yangi = (yangi or "").strip()
    if not eski_n or not yangi:
        return {"ok": False, "xato": "Eski va yangi nom kerak"}
    con = _con()
    rows = con.execute("SELECT id, mahsulot FROM partiyalar").fetchall()
    ids = [r["id"] for r in rows if _ombor_norm(r["mahsulot"]) == eski_n]
    for pid in ids:
        con.execute("UPDATE partiyalar SET mahsulot=? WHERE id=?", (yangi, pid))
    zrows = con.execute("SELECT id, mahsulot FROM zakazlar").fetchall()
    zids = [r["id"] for r in zrows if _ombor_norm(r["mahsulot"]) == eski_n]
    for zid in zids:
        con.execute("UPDATE zakazlar SET mahsulot=? WHERE id=?", (yangi, zid))
    con.commit()
    con.close()
    return {"ok": True, "partiya": len(ids), "zakaz": len(zids)}


def partiya_nomlari():
    """Partiyalarda uchraydigan mahsulot nomlari + nechta partiyada bor + ombordagi mosligi."""
    con = _con()
    rows = con.execute("SELECT mahsulot, COUNT(*) c FROM partiyalar GROUP BY mahsulot ORDER BY c DESC").fetchall()
    con.close()
    out = []
    for r in rows:
        nom = r["mahsulot"]
        pid = ombor_by_name(nom)
        out.append({"nom": nom, "soni": r["c"], "omborda_bor": pid is not None})
    return out


def ombor_recalc(today=None):
    """Ombordagi 'arendada' sonini partiyalardan qayta hisoblaydi.
    Brovdan olingan ulush hisobga olinmaydi. Nomi ombordagi bilan mos kelmaganlar alohida qaytariladi."""
    today = today or today_tk()
    con = _con()
    prows = con.execute("SELECT * FROM partiyalar").fetchall()
    con.close()
    hisob, nomos = {}, {}
    for p in prows:
        p = dict(p)
        h = partiya_hisob(p, today)
        qolgan = float(h["qolgan"])
        if qolgan <= 0:
            continue
        m = float(p.get("miqdor") or 0)
        b = min(float(p.get("brov_miqdor") or 0), m)
        oz = qolgan * ((m - b) / m) if m > 0 else qolgan   # brovdan ulushi chiqarib tashlanadi
        if oz <= 0:
            continue
        pid = ombor_by_name(p["mahsulot"])
        if pid:
            hisob[pid] = hisob.get(pid, 0.0) + oz
        else:
            nomos[p["mahsulot"]] = nomos.get(p["mahsulot"], 0.0) + oz

    con = _con()
    ozgargan = []
    for row in con.execute("SELECT id, name, total, out_qty FROM ombor_mahsulot").fetchall():
        yangi = int(round(hisob.get(row["id"], 0.0)))
        if yangi != int(row["out_qty"]):
            ozgargan.append({"name": row["name"], "eski": int(row["out_qty"]), "yangi": yangi,
                             "omborda": int(row["total"]) - yangi})
            con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (yangi, row["id"]))
    con.commit()
    con.close()
    return {"ok": True, "ozgargan": ozgargan,
            "nomos": sorted(nomos.items(), key=lambda x: -x[1])}


def get_qayd(mijoz_id):
    """Mijozning yagona qayd matni. Eski alohida qaydlar bo'lsa — birlashtiriladi."""
    con = _con()
    r = con.execute("SELECT qayd FROM mijozlar WHERE id=?", (mijoz_id,)).fetchone()
    cur = (r[0] if r else None)
    con.close()
    if cur is not None:
        return cur
    eski = qaydlar_of(mijoz_id)
    if eski:
        return "\n".join(f"{str(q['sana'])[:10]} — {q['matn']}" for q in reversed(eski))
    return ""


def set_qayd(mijoz_id, matn):
    con = _con()
    con.execute("UPDATE mijozlar SET qayd=? WHERE id=?", (matn or "", mijoz_id))
    con.commit()
    con.close()
    return {"ok": True}


# ---------- Tovar lug'ati (nom tekshirish uchun) ----------
# (nom, birlik): "kom" — komplekt (1 kom = 2 ta), "ta" — dona
TOVAR_DEFAULT = [
    ("Oyoq 2m", "kom"), ("Qaychi 2m", "kom"), ("Oyoq 1.5m", "kom"), ("Qaychi 1.5m", "kom"),
    ("Rezba 1m", "ta"), ("Univilka", "ta"), ("Soedinitel", "ta"), ("Balka 3m", "ta"),
    ("Tayrot", "ta"), ("Gayka tayrot", "ta"),
    ("Lesa oyoq", "kom"), ("Lesa80 oyoq", "kom"), ("Lesa qaychi", "kom"),
    ("Taxta", "ta"), ("Balon", "ta"),
    ("Stoyka 4m", "ta"), ("Stoyka 4.5m", "ta"), ("Stoyka 5m", "ta"),
    ("Stoyka 5.5m", "ta"), ("Stoyka 1.2m", "ta"), ("Lyulka", "kom"),
]
KOM_TA = 2.0   # 1 komplekt = 2 ta


def tovar_juftlar():
    """[(nom, birlik), ...] — sozlamadan yoki default."""
    v = get_sozlama("tovar_royxat")
    if v:
        out = []
        for x in v.replace(",", "\n").split("\n"):
            x = x.strip()
            if not x:
                continue
            if "|" in x:
                nom, b = x.split("|", 1)
                out.append((nom.strip(), (b.strip().lower() or "ta")))
            else:
                p = x.rsplit(" ", 1)
                if len(p) == 2 and p[1].lower() in ("kom", "komplekt", "ta", "dona"):
                    out.append((p[0].strip(), "kom" if p[1].lower().startswith("kom") else "ta"))
                else:
                    out.append((x, "ta"))
        if out:
            return out
    return list(TOVAR_DEFAULT)


def tovar_royxat():
    """Faqat nomlar (tekshirish uchun)."""
    return [n for n, _b in tovar_juftlar()]


def tovar_barcha():
    """Tekshirish uchun to'liq ro'yxat: lug'at + ombordagi tovarlar."""
    out, korilgan = [], set()
    for n in tovar_royxat():
        k = _ombor_norm(n)
        if k and k not in korilgan:
            korilgan.add(k)
            out.append(n)
    try:
        for n in ombor_names():
            k = _ombor_norm(n)
            if k and k not in korilgan:
                korilgan.add(k)
                out.append(n)
    except Exception:
        pass
    return out


def tovar_birlik(nom):
    """Tovarning asosiy birligi: 'kom' yoki 'ta'."""
    key = _ombor_norm(nom)
    for n, b in tovar_juftlar():
        if _ombor_norm(n) == key:
            return b
    return "ta"


def set_tovar_royxat(lst):
    if isinstance(lst, str):
        lst = [x.strip() for x in lst.replace(",", "\n").split("\n") if x.strip()]
    satr = []
    for x in lst:
        if isinstance(x, (list, tuple)):
            satr.append(f"{x[0]}|{x[1]}")
        else:
            satr.append(str(x))
    set_sozlama("tovar_royxat", "\n".join(satr))
    return {"ok": True, "soni": len(satr)}


def ombor_koeff(nom, yozilgan_birlik):
    """Ombordan qancha ayirish kerakligi koeffitsienti.
    Tovar 'kom' da yuritilsa: 'kom' yozilsa 1, 'ta' yozilsa 0.5."""
    asos = tovar_birlik(nom)
    y = (yozilgan_birlik or "").lower()
    if asos == "kom":
        if y.startswith("ta") or y.startswith("don"):
            return 1.0 / KOM_TA
        return 1.0
    # asos 'ta' bo'lsa: 'kom' yozilsa 1 kom = 2 ta
    if y.startswith("kom"):
        return KOM_TA
    return 1.0




def set_tolov_turi(mijoz_id, turi):
    """turi: 'naqd' | 'perech' | None"""
    if turi not in ("naqd", "perech", None, ""):
        return {"ok": False, "xato": "Noto'g'ri tur"}
    con = _con()
    con.execute("UPDATE mijozlar SET tolov_turi=? WHERE id=?", ((turi or None), mijoz_id))
    con.commit()
    con.close()
    return {"ok": True}


# ---------- Ilova uchun login/parol ----------
def _parol_hash(parol, tuz="temirchi"):
    """Yangi parollar uchun — PBKDF2-HMAC-SHA256, har parolga tasodifiy tuz.
    Format: pbkdf2$<iteratsiya>$<tuz_hex>$<hash_hex>."""
    import hashlib, os as _os
    tuz_b = _os.urandom(16)
    it = 200000
    dk = hashlib.pbkdf2_hmac("sha256", (parol or "").encode(), tuz_b, it)
    return "pbkdf2$%d$%s$%s" % (it, tuz_b.hex(), dk.hex())


def _parol_eski_sha(parol, tuz="temirchi"):
    """Eski format (orqaga moslik uchun saqlanadi)."""
    import hashlib
    return hashlib.sha256((tuz + "|" + (parol or "")).encode()).hexdigest()


def _parol_tekshir(parol, saqlangan):
    """Saqlangan hash (yangi PBKDF2 yoki eski sha256) parolga mos kelsa True."""
    import hmac as _h, hashlib
    if not saqlangan:
        return False
    if saqlangan.startswith("pbkdf2$"):
        try:
            _, it, tuz_hex, hash_hex = saqlangan.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", (parol or "").encode(),
                                     bytes.fromhex(tuz_hex), int(it))
            return _h.compare_digest(dk.hex(), hash_hex)
        except Exception:
            return False
    return _h.compare_digest(saqlangan, _parol_eski_sha(parol))


def set_parol(uid, login, parol):
    """Xodimga ilova uchun login va parol beradi."""
    login = (login or "").strip().lower()
    if not login or not parol:
        return {"ok": False, "xato": "Login va parol kerak"}
    con = _con()
    band = con.execute("SELECT id FROM xodimlar WHERE LOWER(login)=? AND id<>?", (login, uid)).fetchone()
    if band:
        con.close()
        return {"ok": False, "xato": "Bu login band"}
    r = con.execute("SELECT id FROM xodimlar WHERE id=?", (uid,)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "Bunday xodim yo'q. Avval /xodim_qosh bilan qo'shing."}
    con.execute("UPDATE xodimlar SET login=?, parol_hash=? WHERE id=?", (login, _parol_hash(parol), uid))
    con.commit()
    con.close()
    return {"ok": True, "login": login}


def parolni_ochir(uid):
    con = _con()
    con.execute("UPDATE xodimlar SET login=NULL, parol_hash=NULL WHERE id=?", (uid,))
    con.commit()
    con.close()
    return {"ok": True}


def login_tekshir(login, parol):
    """To'g'ri bo'lsa xodim id sini qaytaradi, aks holda None."""
    login = (login or "").strip().lower()
    if not login or not parol:
        return None
    con = _con()
    r = con.execute("SELECT id, parol_hash FROM xodimlar WHERE LOWER(login)=?", (login,)).fetchone()
    if not r or not r["parol_hash"]:
        con.close()
        return None
    if not _parol_tekshir(parol, r["parol_hash"]):
        con.close()
        return None
    # Eski sha256 hashni jimgina yangi PBKDF2 formatga ko'chiramiz (lazy migratsiya)
    if not r["parol_hash"].startswith("pbkdf2$"):
        try:
            con.execute("UPDATE xodimlar SET parol_hash=? WHERE id=?", (_parol_hash(parol), r["id"]))
            con.commit()
        except Exception:
            pass
    con.close()
    return r["id"]


def loginli_xodimlar():
    con = _con()
    rows = con.execute("SELECT id, ism, rol, login FROM xodimlar WHERE login IS NOT NULL ORDER BY id").fetchall()
    con.close()
    return [dict(r) for r in rows]


# ---------- Umumiy (hamma uchun bitta) login ----------
UMUMIY_ID = 1   # maxsus "umumiy kirish" hisobi (Telegram ID emas)


def set_umumiy_parol(login, parol, rol="xodim"):
    """Hamma ishlatadigan bitta login/parol."""
    login = (login or "").strip().lower()
    if not login or not parol:
        return {"ok": False, "xato": "Login va parol kerak"}
    rol = "admin" if str(rol).lower().startswith("admin") else "xodim"
    con = _con()
    band = con.execute("SELECT id FROM xodimlar WHERE LOWER(login)=? AND id<>?", (login, UMUMIY_ID)).fetchone()
    if band:
        con.close()
        return {"ok": False, "xato": "Bu login boshqa xodimda band"}
    bor = con.execute("SELECT id FROM xodimlar WHERE id=?", (UMUMIY_ID,)).fetchone()
    if bor:
        con.execute("UPDATE xodimlar SET ism=?, rol=?, login=?, parol_hash=? WHERE id=?",
                    ("Umumiy kirish", rol, login, _parol_hash(parol), UMUMIY_ID))
    else:
        con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan, login, parol_hash) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (UMUMIY_ID, "Umumiy kirish", rol, OWNER_ID, now_tk().isoformat(),
                     login, _parol_hash(parol)))
    con.commit()
    con.close()
    return {"ok": True, "login": login, "rol": rol}


def umumiy_ochir():
    con = _con()
    con.execute("DELETE FROM xodimlar WHERE id=?", (UMUMIY_ID,))
    con.commit()
    con.close()
    return {"ok": True}


# ---------- PERECH (buxgalter — faqat perechisleniya mijozlar) ----------
PERECH_ID = 2   # maxsus "perech kirish" hisobi (Telegram ID emas)


def set_perech_parol(login, parol):
    """Buxgalter logini: kirsa faqat perechisleniya mijozlar ko'rinadi."""
    login = (login or "").strip().lower()
    if not login or not parol:
        return {"ok": False, "xato": "Login va parol kerak"}
    con = _con()
    band = con.execute("SELECT id FROM xodimlar WHERE LOWER(login)=? AND id<>?", (login, PERECH_ID)).fetchone()
    if band:
        con.close()
        return {"ok": False, "xato": "Bu login boshqa xodimda band"}
    bor = con.execute("SELECT id FROM xodimlar WHERE id=?", (PERECH_ID,)).fetchone()
    if bor:
        con.execute("UPDATE xodimlar SET ism=?, rol='perech', login=?, parol_hash=? WHERE id=?",
                    ("Buxgalter (perech)", login, _parol_hash(parol), PERECH_ID))
    else:
        con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan, login, parol_hash) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (PERECH_ID, "Buxgalter (perech)", "perech", OWNER_ID, now_tk().isoformat(),
                     login, _parol_hash(parol)))
    con.commit()
    con.close()
    return {"ok": True, "login": login}


def perech_ochir():
    con = _con()
    con.execute("DELETE FROM xodimlar WHERE id=?", (PERECH_ID,))
    con.commit()
    con.close()
    return {"ok": True}


# ---------- LYULKA (faqat lyulka olgan mijozlar; pul ko'rinmaydi; faqat qaytarish) ----------
LYULKA_ID = 3   # maxsus "lyulka kirish" hisobi (Telegram ID emas)


def set_lyulka_parol(login, parol):
    """Lyulka xodimi logini: kirsa faqat lyulka olgan mijozlar va ularning lyulkasi ko'rinadi.
    Pul/to'lov ko'rinmaydi; faqat qaytarish yoza oladi."""
    login = (login or "").strip().lower()
    if not login or not parol:
        return {"ok": False, "xato": "Login va parol kerak"}
    con = _con()
    band = con.execute("SELECT id FROM xodimlar WHERE LOWER(login)=? AND id<>?", (login, LYULKA_ID)).fetchone()
    if band:
        con.close()
        return {"ok": False, "xato": "Bu login boshqa xodimda band"}
    bor = con.execute("SELECT id FROM xodimlar WHERE id=?", (LYULKA_ID,)).fetchone()
    if bor:
        con.execute("UPDATE xodimlar SET ism=?, rol='lyulka', login=?, parol_hash=? WHERE id=?",
                    ("Lyulka xodimi", login, _parol_hash(parol), LYULKA_ID))
    else:
        con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan, login, parol_hash) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (LYULKA_ID, "Lyulka xodimi", "lyulka", OWNER_ID, now_tk().isoformat(),
                     login, _parol_hash(parol)))
    con.commit()
    con.close()
    return {"ok": True, "login": login}


def lyulka_ochir():
    con = _con()
    con.execute("DELETE FROM xodimlar WHERE id=?", (LYULKA_ID,))
    con.commit()
    con.close()
    return {"ok": True}


def _lyulka_mi(nom):
    """Mahsulot nomi lyulkami?"""
    s = (nom or "").strip().lower()
    return ("lyulka" in s) or ("lulka" in s) or ("люл" in s)


def lyulka_mijoz_idlari():
    """Lyulka mahsuloti bor (bir martayam olgan) mijozlar id to'plami."""
    con = _con()
    rows = con.execute("SELECT DISTINCT mijoz_id, mahsulot FROM partiyalar").fetchall()
    con.close()
    return {r["mijoz_id"] for r in rows if _lyulka_mi(r["mahsulot"])}


def lyulka_qoldiq_map():
    """Har bir mijozning lyulka bo'yicha hozir qo'lida turgan (qaytmagan) soni: {mijoz_id: qoldiq}."""
    con = _con()
    rows = con.execute(
        "SELECT p.mijoz_id AS mid, p.mahsulot AS mahsulot, "
        "p.miqdor - COALESCE((SELECT SUM(q.miqdor) FROM qaytarishlar q WHERE q.partiya_id=p.id),0) AS qoldiq "
        "FROM partiyalar p").fetchall()
    con.close()
    out = {}
    for r in rows:
        if _lyulka_mi(r["mahsulot"]):
            q = r["qoldiq"] or 0
            if q > 0:
                out[r["mid"]] = out.get(r["mid"], 0) + q
    return out


def barcha_parollarni_ochir(umumiydan_tashqari=True):
    con = _con()
    if umumiydan_tashqari:
        con.execute("UPDATE xodimlar SET login=NULL, parol_hash=NULL WHERE id NOT IN (?,?,?)", (UMUMIY_ID, PERECH_ID, LYULKA_ID))
    else:
        con.execute("UPDATE xodimlar SET login=NULL, parol_hash=NULL")
    con.commit()
    con.close()
    return {"ok": True}


def yetkazma_sana_ozgartir(mijoz_id, eski_sana, yangi_sana):
    """Bitta yetkazmadagi (bir kundagi) barcha mahsulotlar sanasini birdan o'zgartiradi."""
    eski = str(eski_sana or "")[:10]
    yangi = str(yangi_sana or "")[:10]
    if not eski or not yangi:
        return {"ok": False, "xato": "Sana kerak"}
    con = _con()
    cur = con.execute(
        "UPDATE partiyalar SET chiqgan_sana=? WHERE mijoz_id=? AND substr(chiqgan_sana,1,10)=?",
        (yangi, mijoz_id, eski))
    n = cur.rowcount
    con.commit()
    con.close()
    return {"ok": True, "soni": n, "sana": yangi}


def partiyalarni_toplam_yangila(ozgarishlar):
    """Bir necha partiyani birdan yangilaydi.
    ozgarishlar: [{"id":1,"sana":"2026-07-20","miqdor":10,"kunlik_narx":2000}, ...]"""
    con = _con()
    n, xato = 0, []
    for o in (ozgarishlar or []):
        try:
            pid = int(o.get("id"))
        except Exception:
            continue
        r = con.execute("SELECT mahsulot, miqdor FROM partiyalar WHERE id=?", (pid,)).fetchone()
        if not r:
            continue
        qaytgan = con.execute("SELECT COALESCE(SUM(miqdor),0) FROM qaytarishlar WHERE partiya_id=?",
                              (pid,)).fetchone()[0] or 0
        maydon, qiymat = [], []
        if o.get("sana"):
            maydon.append("chiqgan_sana=?")
            qiymat.append(str(o["sana"])[:10])
        if o.get("miqdor") not in (None, ""):
            try:
                miq = float(str(o["miqdor"]).replace(",", "."))
                if miq < float(qaytgan):
                    xato.append(f"{r['mahsulot']}: {int(qaytgan)} ta qaytgan, soni undan kam bo'lmasin")
                else:
                    maydon.append("miqdor=?")
                    qiymat.append(miq)
            except Exception:
                pass
        if o.get("kunlik_narx") not in (None, ""):
            try:
                maydon.append("kunlik_narx=?")
                qiymat.append(float(str(o["kunlik_narx"]).replace(",", ".")))
            except Exception:
                pass
        if o.get("birlik"):
            maydon.append("birlik=?")
            qiymat.append("kom" if str(o["birlik"]).lower().startswith("kom") else "ta")
        if not maydon:
            continue
        qiymat.append(pid)
        con.execute(f"UPDATE partiyalar SET {', '.join(maydon)} WHERE id=?", qiymat)
        n += 1
    con.commit()
    con.close()
    return {"ok": True, "soni": n, "xatolar": xato}


BROV_DEFAULT = ["Alisher aka", "Oqil aka", "Sardor"]


def brov_kimlar():
    """Brovdan olinadigan odamlar: doimiylar + bazadagilar."""
    con = _con()
    nomlar = list(BROV_DEFAULT)
    for r in con.execute("SELECT DISTINCT brov_kim FROM partiyalar WHERE brov_kim IS NOT NULL AND TRIM(brov_kim)<>''").fetchall():
        nomlar.append(r[0].strip())
    try:
        for r in con.execute("SELECT DISTINCT kim FROM brovlar WHERE kim IS NOT NULL AND TRIM(kim)<>''").fetchall():
            nomlar.append(r[0].strip())
    except Exception:
        pass
    con.close()
    korilgan, out = set(), []
    for n in nomlar:
        k = n.lower()
        if k not in korilgan:
            korilgan.add(k)
            out.append(n)
    out.sort(key=lambda x: x.lower())
    return out


# ---------- Mijoz uchun ochiq havola ----------
def mijoz_by_token(token):
    token = (token or "").strip()
    if not token:
        return None
    con = _con()
    r = con.execute("SELECT id FROM mijozlar WHERE token = ?", (token,)).fetchone()
    con.close()
    return r[0] if r else None


def mijoz_ochiq(token, today=None):
    """Mijozga ko'rsatiladigan ma'lumot (narxlar va ichki qaydlarsiz)."""
    mid = mijoz_by_token(token)
    if not mid:
        return None
    d = mijoz_detail(mid, today)
    if not d:
        return None
    return {
        "mijoz": d["mijoz"],
        "adres": d.get("adres"),
        "qolgan_qarz": d["qolgan_qarz"],
        "hisoblangan": d["hisoblangan"],
        "yolkira": d["yolkira"],
        "remont": d["remont"],
        "tolangan": d["tolangan"],
        "jami_qolgan": d["jami_qolgan"],
        "qolganlar": [{"mahsulot": q["mahsulot"], "qolgan": q["qolgan"],
                       "birlik": q.get("birlik"), "manzillar": q.get("manzillar") or []}
                      for q in (d.get("qolganlar") or [])],
        "tolovlar": [{"summa": t["summa"], "sana": str(t["sana"])[:10]}
                     for t in (d.get("tolovlar") or [])],
        "sana": now_tk().strftime("%d.%m.%Y %H:%M"),
    }


# ================= YETKAZMA VAZIFALARI =================
def vazifa_qosh(mijoz_id, tovarlar, tur="yetkazish", manzil=None, lat=None, lon=None,
                izoh=None, haydovchi=None, sana=None, mijoz_nom=None, telefon=None, haydovchi_id=None):
    import secrets as _sec
    if mijoz_id and not get_mijoz(mijoz_id):
        return {"ok": False, "xato": "Mijoz topilmadi"}
    if not mijoz_id and not (mijoz_nom or "").strip():
        return {"ok": False, "xato": "Mijoz yoki ism kerak"}
    mijoz_id = int(mijoz_id or 0)   # 0 = mijoz hali tanlanmagan
    tovarlar = [t for t in (tovarlar or []) if (t.get("mahsulot") or "").strip()]
    if not tovarlar:
        return {"ok": False, "xato": "Tovar qo'shing"}
    con = _con()
    cur = con.execute(
        """INSERT INTO vazifalar (token, mijoz_id, tur, manzil, lat, lon, izoh, haydovchi, holat, sana, yaratilgan, mijoz_nom, telefon, haydovchi_id)
           VALUES (?,?,?,?,?,?,?,?,'yangi',?,?,?,?,?)""",
        (_sec.token_urlsafe(9), mijoz_id, ("olib_kelish" if str(tur).startswith("olib") else "yetkazish"),
         (manzil or None), lat, lon, (izoh or None), (haydovchi or None),
         str(sana or today_tk().isoformat())[:10], now_tk().isoformat(),
         (mijoz_nom or None), clean_phone(telefon), (int(haydovchi_id) if haydovchi_id else None)))
    vid = cur.lastrowid
    for t in tovarlar:
        try:
            miq = float(str(t.get("miqdor") or 0).replace(",", "."))
        except Exception:
            miq = 0
        if miq <= 0:
            continue
        try:
            narx = float(str(t.get("kunlik_narx") or 0).replace(",", "."))
        except Exception:
            narx = 0
        con.execute("INSERT INTO vazifa_tovar (vazifa_id, mahsulot, miqdor, birlik, kunlik_narx) VALUES (?,?,?,?,?)",
                    (vid, (t.get("mahsulot") or "").strip(), miq,
                     ("kom" if str(t.get("birlik") or "").lower().startswith("kom") else "ta"), narx))
    con.commit()
    tok = con.execute("SELECT token FROM vazifalar WHERE id=?", (vid,)).fetchone()[0]
    con.close()
    return {"ok": True, "id": vid, "token": tok}


def _vazifa_row(r, con):
    d = dict(r)
    d["tovarlar"] = [dict(x) for x in con.execute(
        "SELECT mahsulot, miqdor, birlik, kunlik_narx FROM vazifa_tovar WHERE vazifa_id=?", (r["id"],)).fetchall()]
    m = con.execute("SELECT ism, telefon FROM mijozlar WHERE id=?", (r["mijoz_id"],)).fetchone() if r["mijoz_id"] else None
    d["mijoz"] = (m["ism"] if m else (d.get("mijoz_nom") or "Yangi mijoz"))
    d["telefon"] = (m["telefon"] if m else d.get("telefon"))
    return d


def vazifalar(holat=None, limit=100):
    con = _con()
    if holat:
        rows = con.execute("SELECT * FROM vazifalar WHERE holat=? ORDER BY id DESC LIMIT ?",
                           (holat, limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM vazifalar ORDER BY (holat='bajarildi'), id DESC LIMIT ?",
                           (limit,)).fetchall()
    out = [_vazifa_row(r, con) for r in rows]
    con.close()
    return out


def vazifa_by_token(token):
    con = _con()
    r = con.execute("SELECT * FROM vazifalar WHERE token=?", ((token or "").strip(),)).fetchone()
    d = _vazifa_row(r, con) if r else None
    con.close()
    return d


def vazifa_holat(vazifa_id, holat):
    if holat not in ("yangi", "yolda", "bajarildi", "bekor"):
        return {"ok": False, "xato": "holat"}
    con = _con()
    con.execute("UPDATE vazifalar SET holat=? WHERE id=?", (holat, vazifa_id))
    con.commit()
    con.close()
    return {"ok": True}


def vazifa_ochir(vazifa_id):
    con = _con()
    con.execute("DELETE FROM vazifa_tovar WHERE vazifa_id=?", (vazifa_id,))
    con.execute("DELETE FROM vazifalar WHERE id=?", (vazifa_id,))
    con.commit()
    con.close()
    return {"ok": True}


def vazifa_bajarildi(vazifa_id, rasm=None, imzo=None, qabul_qildi=None):
    con = _con()
    con.execute("""UPDATE vazifalar SET holat='bajarildi', bajarilgan=?, rasm=COALESCE(?,rasm),
                   imzo=COALESCE(?,imzo), qabul_qildi=COALESCE(?,qabul_qildi) WHERE id=?""",
                (now_tk().isoformat(), rasm, imzo, (qabul_qildi or None), vazifa_id))
    con.commit()
    con.close()
    return {"ok": True}


def mijoz_by_phone(tel):
    """Telefon raqami bo'yicha mijozni topadi (bir nechta raqamli mijozlar ham)."""
    t = clean_phone(tel)
    if not t:
        return None
    t9 = t[-9:] if len(t) >= 9 else t
    con = _con()
    rows = con.execute("SELECT id, telefon FROM mijozlar ORDER BY id").fetchall()
    con.close()
    for r in rows:
        for x in phone_list(r["telefon"]):
            xx = x[-9:] if len(x) >= 9 else x
            if xx and xx == t9:
                return r["id"]
    return None


def vazifa_mijozini_aniqla(vazifa, telefon=None, bolim="ijara"):
    """Tasdiqlashda: raqam bo'yicha mijozni topadi, bo'lmasa yangisini ochadi.
    Qaytaradi: (mijoz_id, yangimi)"""
    tel = clean_phone(telefon) or clean_phone(vazifa.get("telefon"))
    if tel:
        mid = mijoz_by_phone(tel)
        if mid:
            # raqam mijozda yo'q bo'lsa — qo'shib qo'yamiz
            m = get_mijoz(mid)
            bor = phone_list(m["telefon"]) if m else []
            if tel not in bor:
                update_mijoz(mid, m["ism"], " ".join(bor + [tel]))
            return (mid, False)
    if vazifa.get("mijoz_id"):
        mid = vazifa["mijoz_id"]
        if get_mijoz(mid):
            if tel:
                m = get_mijoz(mid)
                bor = phone_list(m["telefon"])
                if tel not in bor:
                    update_mijoz(mid, m["ism"], " ".join(bor + [tel]))
            return (mid, False)
    ism = (vazifa.get("mijoz_nom") or "").strip() or (f"Yangi mijoz {tel[-4:]}" if tel else "Yangi mijoz")
    return (add_mijoz(ism, tel, bolim=bolim), True)


# ================= HAYDOVCHILAR =================
def haydovchi_qosh(uid, ism=None, telefon=None):
    con = _con()
    bor = con.execute("SELECT id FROM haydovchilar WHERE id=?", (uid,)).fetchone()
    if bor:
        con.execute("UPDATE haydovchilar SET ism=COALESCE(?,ism), telefon=COALESCE(?,telefon), faol=1 WHERE id=?",
                    (ism or None, clean_phone(telefon), uid))
    else:
        con.execute("INSERT INTO haydovchilar (id, ism, telefon, faol, yaratilgan) VALUES (?,?,?,1,?)",
                    (uid, ism or None, clean_phone(telefon), now_tk().isoformat()))
    con.commit()
    con.close()
    return {"ok": True, "id": uid, "ism": ism}


def haydovchi_ochir(uid):
    con = _con()
    con.execute("DELETE FROM haydovchilar WHERE id=?", (uid,))
    con.commit()
    con.close()
    return {"ok": True}


def haydovchilar(faqat_faol=True):
    con = _con()
    q = "SELECT * FROM haydovchilar" + (" WHERE faol=1" if faqat_faol else "") + " ORDER BY ism, id"
    rows = con.execute(q).fetchall()
    con.close()
    return [dict(r) for r in rows]


def haydovchi_bormi(uid):
    con = _con()
    r = con.execute("SELECT 1 FROM haydovchilar WHERE id=? AND faol=1", (uid,)).fetchone()
    con.close()
    return r is not None


def haydovchi_vazifalari(uid, limit=20):
    """Haydovchining tugallanmagan vazifalari."""
    con = _con()
    rows = con.execute(
        "SELECT * FROM vazifalar WHERE haydovchi_id=? AND holat IN ('yangi','yolda') ORDER BY id DESC LIMIT ?",
        (uid, limit)).fetchall()
    out = [_vazifa_row(r, con) for r in rows]
    con.close()
    return out


def set_mijoz_loc(mijoz_id, lat, lon):
    con = _con()
    con.execute("UPDATE mijozlar SET lat=?, lon=? WHERE id=?",
                (float(lat) if lat not in (None, "") else None,
                 float(lon) if lon not in (None, "") else None, mijoz_id))
    con.commit()
    con.close()
    return {"ok": True}


# ==========================================================================
# SOTUV OMBORI — bo'lim (ijara/sotuv) bo'yicha alohida ombor.
# Bu blok fayl oxirida turadi va yuqoridagi ombor funksiyalarini BEKOR qiladi
# (Python oxirgi ta'rifni ishlatadi). Shu tufayli chalkash eski kodga tegilmaydi.
# ==========================================================================

def _bl(b):
    """Bo'limni normallashtiradi: 'sotuv' bo'lsa sotuv, aks holda ijara."""
    return "sotuv" if str(b or "").strip().lower() == "sotuv" else "ijara"


_prev_init_db_ = init_db


def init_db():
    _prev_init_db_()
    con = _con()
    for tbl in ("ombor_mahsulot", "ombor_tarix"):
        try:
            con.execute(f"ALTER TABLE {tbl} ADD COLUMN bolim TEXT NOT NULL DEFAULT 'ijara'")
        except Exception:
            pass
    # Metrda o'lchanadigan materiallar uchun truba (dona) soni — ko'rsatish uchun
    try:
        con.execute("ALTER TABLE ombor_mahsulot ADD COLUMN donasi REAL NOT NULL DEFAULT 0")
    except Exception:
        pass
    # Eski yozuvlarning hammasi — ijara ombori
    con.execute("UPDATE ombor_mahsulot SET bolim='ijara' WHERE bolim IS NULL OR bolim=''")
    con.execute("UPDATE ombor_tarix   SET bolim='ijara' WHERE bolim IS NULL OR bolim=''")
    # Yopish (kesim) sanasi — partiya bo'yicha hisobni muzlatish uchun
    try:
        con.execute("ALTER TABLE partiyalar ADD COLUMN kesim_sana TEXT")
    except Exception:
        pass
    # Kirish so'rovlari (yangi odam /start bossa — ega tasdiqlaydi)
    con.execute("""CREATE TABLE IF NOT EXISTS ruxsat_sorov(
        uid INTEGER PRIMARY KEY, username TEXT, ism TEXT, vaqt TEXT)""")
    # Audit jurnal — kim / nima / qachon o'zgartirdi
    con.execute("""CREATE TABLE IF NOT EXISTS audit(
        id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, ism TEXT,
        amal TEXT, tafsilot TEXT, mijoz_id INTEGER, manba TEXT, vaqt TEXT)""")
    con.commit()
    con.close()
    try:
        rollarni_seed()
    except Exception:
        pass


def mijoz_bolim(mijoz_id):
    """Mijozning bo'limi: 'ijara' yoki 'sotuv'."""
    con = _con()
    r = con.execute("SELECT bolim FROM mijozlar WHERE id=?", (mijoz_id,)).fetchone()
    con.close()
    return _bl(r["bolim"] if r else None)


def ombor_list(bolim="ijara"):
    bolim = _bl(bolim)
    con = _con()
    rows = con.execute(
        "SELECT id, name, total, out_qty, donasi FROM ombor_mahsulot WHERE bolim=? ORDER BY sort_order, name",
        (bolim,)).fetchall()
    con.close()
    return [{"id": r["id"], "name": r["name"], "total": r["total"], "out": r["out_qty"],
             "omborda": r["total"] - r["out_qty"], "donasi": r["donasi"] or 0} for r in rows]


def ombor_meta_set(nom, total_m=None, donasi=None, bolim="ijara"):
    """Material jami (metr) va truba (dona) sonini o'rnatadi. Material bo'lmasa — qo'shadi.
    Mavjud bo'lsa — total/donasini yangilaydi (out_qty total dan oshmaydi)."""
    bolim = _bl(bolim)
    pid = ombor_by_name(nom, bolim)
    con = _con()
    if pid is None:
        n = con.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM ombor_mahsulot").fetchone()[0]
        pid = _ombor_slug(nom) + "-" + str(int(now_tk().timestamp()))
        con.execute(
            "INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order, bolim, donasi) VALUES (?,?,?,0,?,?,?)",
            (pid, nom, int(total_m or 0), n, bolim, float(donasi or 0)))
        act = "yangi"
    else:
        if total_m is not None:
            r = con.execute("SELECT out_qty FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
            oq = min(r["out_qty"], int(total_m))
            con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (int(total_m), oq, pid))
        if donasi is not None:
            con.execute("UPDATE ombor_mahsulot SET donasi=? WHERE id=?", (float(donasi), pid))
        act = "yangilandi"
    con.commit()
    con.close()
    return act


def ombor_by_name(nom, bolim="ijara"):
    bolim = _bl(bolim)
    key = _ombor_norm(nom)
    if not key:
        return None
    con = _con()
    rows = con.execute("SELECT id, name FROM ombor_mahsulot WHERE bolim=?", (bolim,)).fetchall()
    con.close()
    for r in rows:
        if _ombor_norm(r["name"]) == key:
            return r["id"]
    return None


def ombor_names(bolim="ijara"):
    bolim = _bl(bolim)
    con = _con()
    rows = con.execute(
        "SELECT name FROM ombor_mahsulot WHERE bolim=? ORDER BY sort_order, name", (bolim,)).fetchall()
    con.close()
    return [r["name"] for r in rows]


def ombor_apply_by_name(nom, tur, miqdor, bolim="ijara"):
    """Chiqish/qaytarishdan avtomat chaqiriladi. Faqat shu bo'lim omboriga ta'sir qiladi."""
    bolim = _bl(bolim)
    pid = ombor_by_name(nom, bolim)
    if not pid:
        return (False, None)
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return (False, None)
    con = _con()
    r = con.execute("SELECT total, out_qty, name FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    total, out, name = r["total"], r["out_qty"], r["name"]
    if tur == "out":
        out += miqdor
    elif tur == "ret":
        out = max(0, out - miqdor)
    else:
        con.close()
        return (False, None)
    con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (out, pid))
    ombor = total - out
    con.execute(
        "INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, ts, bolim) VALUES (?,?,?,?,?,?,?)",
        (pid, name, "ij_" + tur, miqdor, ombor, now_tk().isoformat(), bolim))
    con.commit()
    con.close()
    return (True, name)


def ombor_move(pid, tur, miqdor, izoh=None):
    """Qo'lda harakat (id bo'yicha — bo'lim id orqali aniqlanadi)."""
    miqdor = int(round(float(miqdor or 0)))
    if miqdor <= 0:
        return {"ok": False, "xato": "Miqdor noto'g'ri"}
    if tur not in ("out", "ret", "add", "writeoff"):
        return {"ok": False, "xato": "tur"}
    con = _con()
    r = con.execute("SELECT total, out_qty, name, bolim FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "topilmadi"}
    total, out, name, bolim = r["total"], r["out_qty"], r["name"], _bl(r["bolim"])
    if tur == "out":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        out += miqdor
    elif tur == "ret":
        if miqdor > out:
            con.close(); return {"ok": False, "xato": "Arendadagidan ko'p"}
        out -= miqdor
    elif tur == "add":
        total += miqdor
    elif tur == "writeoff":
        if miqdor > total - out:
            con.close(); return {"ok": False, "xato": "Omborda yetarli emas"}
        total -= miqdor
    con.execute("UPDATE ombor_mahsulot SET total=?, out_qty=? WHERE id=?", (total, out, pid))
    ombor = total - out
    try:
        con.execute(
            "INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, izoh, ts, bolim) VALUES (?,?,?,?,?,?,?,?)",
            (pid, name, tur, miqdor, ombor, (izoh or None), now_tk().isoformat(), bolim))
    except Exception:
        try:
            con.execute("ALTER TABLE ombor_tarix ADD COLUMN izoh TEXT")
        except Exception:
            pass
        con.execute(
            "INSERT INTO ombor_tarix (mahsulot_id, mahsulot_nom, tur, miqdor, ombor_after, ts, bolim) VALUES (?,?,?,?,?,?,?)",
            (pid, name, tur, miqdor, ombor, now_tk().isoformat(), bolim))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": out, "omborda": ombor}


def ombor_add(name, total=0, bolim="ijara"):
    bolim = _bl(bolim)
    name = (name or "").strip()
    if not name:
        return {"ok": False, "xato": "nom"}
    total = max(0, int(round(float(total or 0))))
    con = _con()
    n = con.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM ombor_mahsulot").fetchone()[0]
    pid = _ombor_slug(name) + "-" + bolim + "-" + str(int(now_tk().timestamp()))
    con.execute("INSERT INTO ombor_mahsulot (id, name, total, out_qty, sort_order, bolim) VALUES (?,?,?,0,?,?)",
                (pid, name, total, n, bolim))
    con.commit()
    con.close()
    return {"ok": True, "id": pid, "name": name, "total": total, "out": 0, "omborda": total, "bolim": bolim}


def ombor_history(pid=None, limit=200, bolim=None):
    con = _con()
    if pid:
        rows = con.execute("SELECT * FROM ombor_tarix WHERE mahsulot_id=? ORDER BY id DESC LIMIT ?",
                           (pid, limit)).fetchall()
    elif bolim:
        rows = con.execute("SELECT * FROM ombor_tarix WHERE bolim=? ORDER BY id DESC LIMIT ?",
                           (_bl(bolim), limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM ombor_tarix ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def ombor_match_name(nom, cutoff=0.62, bolim="ijara"):
    """Nomni SHU BO'LIM ombordagi eng yaqin tovarga moslaydi."""
    import difflib
    bolim = _bl(bolim)
    s = (nom or "").strip()
    if not s:
        return (None, False)
    names = ombor_names(bolim)
    if not names:
        return (None, False)
    key = _ombor_norm(s)
    norm_map = {_ombor_norm(n): n for n in names}
    if key in norm_map:
        return (norm_map[key], True)
    for k, n in norm_map.items():
        if k and (k in key or key in k) and abs(len(k) - len(key)) <= 4:
            return (n, False)
    best = difflib.get_close_matches(key, list(norm_map.keys()), n=1, cutoff=cutoff)
    if best:
        return (norm_map[best[0]], False)
    return (None, False)


def ombor_recalc(today=None, bolim=None):
    """Ombordagi 'arendada' sonini partiyalardan qayta hisoblaydi — HAR BO'LIM alohida.
    bolim=None bo'lsa ikkala bo'lim ham qayta sanaladi."""
    today = today or today_tk()
    con = _con()
    prows = con.execute(
        "SELECT p.*, m.bolim AS _mbolim, m.id AS _mid FROM partiyalar p LEFT JOIN mijozlar m ON m.id=p.mijoz_id"
    ).fetchall()
    con.close()

    # hisob[(bolim,pid)] = arendadagi son
    hisob, nomos = {}, {}
    for p in prows:
        p = dict(p)
        if p.get("_mid") is None:
            continue  # o'chirilgan mijoz (yacheyka) — sanoqqa kirmaydi
        pb = _bl(p.get("_mbolim"))
        h = partiya_hisob(p, today)
        qolgan = float(h["qolgan"])
        if qolgan <= 0:
            continue
        m = float(p.get("miqdor") or 0)
        b = min(float(p.get("brov_miqdor") or 0), m)
        oz = qolgan * ((m - b) / m) if m > 0 else qolgan
        if oz <= 0:
            continue
        pid = ombor_by_name(p["mahsulot"], pb)
        if pid:
            hisob[pid] = hisob.get(pid, 0.0) + oz
        else:
            nomos[(pb, p["mahsulot"])] = nomos.get((pb, p["mahsulot"]), 0.0) + oz

    bolimlar = [_bl(bolim)] if bolim else ["ijara", "sotuv"]
    con = _con()
    ozgargan = []
    for bb in bolimlar:
        for row in con.execute("SELECT id, name, total, out_qty FROM ombor_mahsulot WHERE bolim=?", (bb,)).fetchall():
            yangi = int(round(hisob.get(row["id"], 0.0)))
            if yangi != int(row["out_qty"]):
                ozgargan.append({"name": row["name"], "bolim": bb, "eski": int(row["out_qty"]),
                                 "yangi": yangi, "omborda": int(row["total"]) - yangi})
                con.execute("UPDATE ombor_mahsulot SET out_qty=? WHERE id=?", (yangi, row["id"]))
    con.commit()
    con.close()
    return {"ok": True, "ozgargan": ozgargan,
            "nomos": sorted(({"nom": k[1], "bolim": k[0], "soni": v} for k, v in nomos.items()),
                            key=lambda x: -x["soni"])}


# ==========================================================================
# YOPISH / KESIM SANASI — partiya hisobini tanlangan kunda muzlatish.
# (Fayl oxirida — yuqoridagi partiya_hisob'ni bekor qiladi.)
# ==========================================================================

def partiya_hisob(p, today=None, kesim=False):
    today = today or today_tk()
    issue = _pdate(p["chiqgan_sana"])
    daily = p["kunlik_narx"]
    # Yopish sanasi: normal hisobda ham amal qiladi — hisob shu kunda muzlaydi
    # Yopish (kesim_sana) sanasi — har ikkala rejimda ham amal qiladi:
    # rent shu kunda muzlaydi. (Avval faqat normal rejimda ishlardi; shuning uchun
    # "sanadan-sanagacha" hisobotda yopilgan mijozning qarzi oshib ketardi.)
    cut = None
    ks = (p.get("kesim_sana") if isinstance(p, dict) else None)
    if ks:
        try:
            cut = _pdate(ks)
        except Exception:
            cut = None
    # Tarixiy kesim (snapshot): yopish o'sha kundan keyin bo'lsa — hali amal qilmaydi.
    end = min(today, cut) if cut else today
    narx = 0.0
    qaytgan = 0.0
    rets = returns_for(p["id"])
    if kesim:
        kes = str(today)[:10]
        rets = [r for r in rets if str(r["qaytgan_sana"])[:10] <= kes]
    # Rent faqat OLINGAN miqdorgacha yoziladi (ortiqcha qaytarishga arenda yozilmaydi)
    rets_sorted = sorted(rets, key=lambda r: str(r["qaytgan_sana"])[:10])
    qaytgan_bill = 0.0
    qayt_out = []   # har bir qaytarish uchun: necha kun ishladi, qancha summa
    for r in rets_sorted:
        rd = _pdate(r["qaytgan_sana"])
        if cut and rd > cut:
            rd = cut  # yopishdan keyingi qaytarish -> yopish kunigacha hisoblanadi
        cap = p["miqdor"] - qaytgan_bill          # qolgan billing sig'imi
        bill_qty = r["miqdor"] if r["miqdor"] < cap else cap
        if bill_qty < 0:
            bill_qty = 0.0
        _kun = _billable_days(issue, rd)
        narx += bill_qty * daily * _kun
        qaytgan_bill += bill_qty
        qaytgan += r["miqdor"]
        qayt_out.append({"id": r["id"], "miqdor": r["miqdor"],
                         "qaytgan_sana": str(r["qaytgan_sana"])[:10],
                         "kun": _kun, "kunlik_narx": daily,
                         "summa": round(bill_qty * daily * _kun)})
    qolgan_haqiqiy = p["miqdor"] - qaytgan        # manfiy bo'lishi mumkin (ortiqcha qaytarish)
    qolgan = qolgan_haqiqiy if qolgan_haqiqiy > 0 else 0.0
    ortiqcha = (qaytgan - p["miqdor"]) if qaytgan > p["miqdor"] else 0.0
    kunlar = 0
    if qolgan > 0:
        kunlar = _billable_days(issue, end)
        narx += qolgan * daily * kunlar
    return {
        "id": p["id"], "partiya_raqam": p["partiya_raqam"], "mahsulot": p["mahsulot"],
        "miqdor": p["miqdor"], "qolgan": qolgan, "kunlik_narx": daily,
        "chiqgan_sana": str(p["chiqgan_sana"])[:10], "kunlar": kunlar, "narx": narx,
        "birlik": (p.get("birlik") if isinstance(p, dict) else None) or tovar_birlik(p["mahsulot"]),
        "qaytgan": qaytgan, "ortiqcha": ortiqcha,
        "kesim_sana": (p.get("kesim_sana") if isinstance(p, dict) else None),
        "qaytarishlar": sorted(qayt_out, key=lambda x: x["qaytgan_sana"]),
    }


def _fifo_qaytarish_tuzat(mijoz_id, mahsulot):
    """Har qaytarish O'Z partiyasida qoladi; faqat partiya SIG'IMIDAN ortib ketgan
    (over-return) qism boshqa partiyalarga chiqgan sana bo'yicha o'tadi.

    Nega: ilgari (dastlabki versiyada) hamma qaytarish eng eski partiyaga surib
    yuborilardi — natijada noyabr partiyasini qaytarsang, oktabrniki ham qaytib
    qolardi. Endi oddiy qaytarish o'z joyida turadi; faqat partiyaga sig'maydigan
    ortiqcha qism (masalan eski sanali yangi chiqish qo'shilgach) oqib o'tadi."""
    if not mahsulot:
        return
    con = _con()
    try:
        lots = [dict(r) for r in con.execute(
            "SELECT id, miqdor, chiqgan_sana FROM partiyalar "
            "WHERE mijoz_id=? AND lower(mahsulot)=lower(?) "
            "ORDER BY substr(chiqgan_sana,1,10), id",
            (mijoz_id, mahsulot)).fetchall()]
        if not lots:
            return
        pids = [l["id"] for l in lots]
        qs = ",".join("?" * len(pids))
        rrows = [dict(r) for r in con.execute(
            "SELECT id, partiya_id, miqdor, qaytgan_sana FROM qaytarishlar "
            "WHERE partiya_id IN (%s)" % qs, pids).fetchall()]
        if not rrows:
            return
        cap = {l["id"]: float(l["miqdor"] or 0) for l in lots}
        used = {l["id"]: 0.0 for l in lots}
        yangi = []            # (partiya_id, miqdor, sana) — joyida qolganlar
        overflow = []         # (sana, miqdor) — sig'imdan ortib oqib o'tadiganlar

        # 1) Har qaytarish avval O'Z partiyasida qoladi (sig'imgacha), ortig'i overflow
        by_lot = {}
        for r in rrows:
            by_lot.setdefault(r["partiya_id"], []).append(r)
        for pid, rs in by_lot.items():
            rs.sort(key=lambda r: str(r["qaytgan_sana"])[:10])
            c = cap.get(pid, 0.0)
            for r in rs:
                q = float(r["miqdor"] or 0)
                sana = str(r["qaytgan_sana"])[:10]
                room = c - used.get(pid, 0.0)
                if room <= 1e-9:
                    overflow.append((sana, q))
                    continue
                take = q if q <= room else room
                yangi.append((pid, take, sana))
                used[pid] = used.get(pid, 0.0) + take
                if q - take > 1e-9:
                    overflow.append((sana, q - take))

        # 2) Overflow'ni boshqa partiyalarga chiqgan sana bo'yicha (FIFO) taqsimlaymiz
        overflow.sort(key=lambda e: e[0])
        for sana, q in overflow:
            left = q
            for l in lots:
                if left <= 1e-9:
                    break
                room = cap.get(l["id"], 0.0) - used.get(l["id"], 0.0)
                if room <= 1e-9:
                    continue
                take = left if left <= room else room
                yangi.append((l["id"], take, sana))
                used[l["id"]] = used.get(l["id"], 0.0) + take
                left -= take
            if left > 1e-9:            # hamma sig'im to'ldi — oxirgi lotga (minus/ortiqcha)
                yangi.append((lots[-1]["id"], left, sana))
                used[lots[-1]["id"]] = used.get(lots[-1]["id"], 0.0) + left

        eski_k = sorted((r["partiya_id"], round(float(r["miqdor"] or 0), 3), str(r["qaytgan_sana"])[:10])
                        for r in rrows)
        yangi_k = sorted((pid, round(qq, 3), s) for pid, qq, s in yangi)
        if eski_k == yangi_k:                                      # o'zgarmagan — yozmaymiz
            return
        con.execute("DELETE FROM qaytarishlar WHERE partiya_id IN (%s)" % qs, pids)
        con.executemany("INSERT INTO qaytarishlar (partiya_id, miqdor, qaytgan_sana) VALUES (?,?,?)", yangi)
        con.commit()
    finally:
        con.close()


def _return_product(rid):
    """Qaytarish id'si bo'yicha (mijoz_id, mahsulot) — FIFO qayta taqsimlash uchun."""
    con = _con()
    try:
        r = con.execute(
            "SELECT p.mijoz_id AS mid, p.mahsulot AS mah FROM qaytarishlar q "
            "JOIN partiyalar p ON p.id=q.partiya_id WHERE q.id=?", (rid,)).fetchone()
    finally:
        con.close()
    return (r["mid"], r["mah"]) if r else (None, None)


def _kesim_where(mijoz_id, mahsulot=None, partiya_id=None):
    q = " WHERE mijoz_id=?"
    args = [mijoz_id]
    if partiya_id:
        q += " AND id=?"; args.append(partiya_id)
    elif mahsulot:
        q += " AND lower(mahsulot)=lower(?)"; args.append(mahsulot)
    return q, args


def partiya_kesim_set(mijoz_id, sana, mahsulot=None, partiya_id=None):
    """Yopish (kesim) sanasini qo'yadi. mahsulot/partiya_id berilmasa — hamma partiya."""
    s = str(sana)[:10]
    where, args = _kesim_where(mijoz_id, mahsulot, partiya_id)
    con = _con()
    cur = con.execute("UPDATE partiyalar SET kesim_sana=?" + where, [s] + args)
    n = cur.rowcount
    con.commit(); con.close()
    return n


def partiya_kesim_clear(mijoz_id, mahsulot=None, partiya_id=None):
    """Yopishni bekor qiladi (kesim_sana=NULL) — hisob bugundan davom etadi."""
    where, args = _kesim_where(mijoz_id, mahsulot, partiya_id)
    con = _con()
    cur = con.execute("UPDATE partiyalar SET kesim_sana=NULL" + where, args)
    n = cur.rowcount
    con.commit(); con.close()
    return n


def partiya_yop_qaytar(mijoz_id, sana, mahsulot=None, partiya_id=None):
    """Tanlangan partiyalardagi QOLGAN mollarni o'sha sanada to'liq qaytgan deb yozadi
    va omborga qaytaradi. (Yopish + omborga qaytarish varianti uchun.)"""
    s = str(sana)[:10]
    bolim = mijoz_bolim(mijoz_id)
    where, args = _kesim_where(mijoz_id, mahsulot, partiya_id)
    con = _con()
    rows = [dict(r) for r in con.execute("SELECT * FROM partiyalar" + where, args).fetchall()]
    con.close()
    n = 0
    for p in rows:
        qolgan = partiya_hisob(p)["qolgan"]
        if qolgan and qolgan > 0:
            add_return(p["id"], qolgan, s)
            try:
                ombor_apply_by_name(p["mahsulot"], "ret", qolgan, bolim=bolim)
            except Exception:
                pass
            n += 1
    return n


def mijoz_qarz_preview(mijoz_id, sana, mahsulot=None, partiya_id=None):
    """Tanlangan sanagacha (o'tmish YOKI kelajak) qarz qancha bo'lishini SAQLAMASDAN hisoblaydi.
    Ko'rsat (preview) uchun: in-scope partiyalar o'sha kunga proyeksiya qilinadi, qolgani bugungi holatda."""
    s = str(sana)[:10]
    if not get_mijoz(mijoz_id):
        return None
    try:
        sd = _pdate(s)
    except Exception:
        sd = None
    narx = 0.0
    jami_qolgan = 0.0
    for p in partiyalar_of(mijoz_id):
        pp = dict(p)
        pp.pop("kesim_sana", None)  # preview'da saqlangan yopishni e'tiborga olmaymiz, aniq proyeksiya
        inscope = True
        if partiya_id and pp.get("id") != partiya_id:
            inscope = False
        elif mahsulot and (pp.get("mahsulot") or "").lower() != str(mahsulot).lower():
            inscope = False
        h = partiya_hisob(pp, today=sd) if (inscope and sd) else partiya_hisob(pp)
        narx += h["narx"]
        jami_qolgan += h["qolgan"]
    tolangan = sum(t["summa"] for t in tolovlar_of(mijoz_id))
    qo = qoshimcha_of(mijoz_id)
    yolkira = sum(x["summa"] for x in qo if x["tur"] == "yolkira")
    remont = sum(x["summa"] for x in qo if x["tur"] == "remont")
    return {"qolgan_qarz": round(narx + yolkira + remont - tolangan), "jami_qolgan": jami_qolgan}


# ==========================================================================
# KIRISH SO'ROVLARI — yangi odam /start bossa, ega tugma bilan ruxsat beradi
# ==========================================================================

def ruxsat_sorov_qosh(uid, username=None, ism=None):
    """So'rov qo'shadi. True qaytarsa — birinchi marta (egaga xabar yuborish kerak)."""
    con = _con()
    try:
        con.execute("CREATE TABLE IF NOT EXISTS ruxsat_sorov(uid INTEGER PRIMARY KEY, username TEXT, ism TEXT, vaqt TEXT)")
    except Exception:
        pass
    bor = con.execute("SELECT 1 FROM ruxsat_sorov WHERE uid=?", (uid,)).fetchone()
    if not bor:
        con.execute("INSERT INTO ruxsat_sorov(uid,username,ism,vaqt) VALUES(?,?,?,?)",
                    (uid, username, ism, now_tk().isoformat()))
        con.commit()
    con.close()
    return not bor


def ruxsat_sorov_ochir(uid):
    con = _con()
    con.execute("DELETE FROM ruxsat_sorov WHERE uid=?", (uid,))
    con.commit(); con.close()


def ruxsat_sorov_get(uid):
    con = _con()
    r = con.execute("SELECT * FROM ruxsat_sorov WHERE uid=?", (uid,)).fetchone()
    con.close()
    return dict(r) if r else None


def ruxsat_sorovlar():
    con = _con()
    try:
        rows = con.execute("SELECT * FROM ruxsat_sorov ORDER BY vaqt DESC").fetchall()
    except Exception:
        rows = []
    con.close()
    return [dict(r) for r in rows]


# ==========================================================================
# AUDIT JURNAL — har bir o'zgarish: kim, nima, qachon, qaysi mijoz
# ==========================================================================

def audit_qosh(uid, ism, amal, tafsilot="", mijoz_id=None, manba="bot"):
    try:
        con = _con()
        con.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, ism TEXT, amal TEXT, tafsilot TEXT, mijoz_id INTEGER, manba TEXT, vaqt TEXT)")
        con.execute("INSERT INTO audit(uid,ism,amal,tafsilot,mijoz_id,manba,vaqt) VALUES(?,?,?,?,?,?,?)",
                    (uid, ism, amal, tafsilot, mijoz_id, manba, now_tk().isoformat()))
        con.commit(); con.close()
    except Exception:
        pass


def audit_ism(uid):
    try:
        x = get_xodim(uid)
        if x and x.get("ism"):
            return x["ism"]
    except Exception:
        pass
    return str(uid)


def audit_royxat(limit=30):
    con = _con()
    try:
        rows = con.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    except Exception:
        rows = []
    con.close()
    return [dict(r) for r in rows]


def audit_mijoz(mijoz_id, limit=20):
    con = _con()
    try:
        rows = con.execute("SELECT * FROM audit WHERE mijoz_id=? ORDER BY id DESC LIMIT ?", (mijoz_id, limit)).fetchall()
    except Exception:
        rows = []
    con.close()
    return [dict(r) for r in rows]


def qaytarish_yangila(return_id, miqdor=None, partiya_id=None, sana=None):
    """Qaytarilgan mahsulotni tahrirlaydi: son, qaysi partiyadan (mahsulot), sana."""
    con = _con()
    sets, vals = [], []
    if miqdor is not None:
        sets.append("miqdor=?"); vals.append(float(miqdor or 0))
    if partiya_id is not None:
        sets.append("partiya_id=?"); vals.append(int(partiya_id))
    if sana:
        sets.append("qaytgan_sana=?"); vals.append(str(sana)[:10])
    if sets:
        vals.append(return_id)
        con.execute(f"UPDATE qaytarishlar SET {', '.join(sets)} WHERE id=?", vals)
        con.commit()
    con.close()


# ==================== GPS kuzatuv ====================
import secrets as _secrets
import math as _math


def haydovchi_kuzat_token(hid):
    """Haydovchining doimiy kuzatuv tokenini oladi (bo'lmasa yaratadi)."""
    con = _con()
    r = con.execute("SELECT kuzat_token FROM haydovchilar WHERE id=?", (hid,)).fetchone()
    tok = r["kuzat_token"] if r and r["kuzat_token"] else None
    if not tok:
        tok = _secrets.token_urlsafe(10)
        con.execute("UPDATE haydovchilar SET kuzat_token=? WHERE id=?", (tok, hid))
        con.commit()
    con.close()
    return tok


def haydovchi_by_kuzat_token(token):
    con = _con()
    r = con.execute("SELECT * FROM haydovchilar WHERE kuzat_token=?", (token,)).fetchone()
    con.close()
    return dict(r) if r else None


def gps_qosh(hid, points):
    """points: [{lat, lon, vaqt(iso), acc}] — ko'p nuqtani birga saqlaydi."""
    if not points:
        return 0
    con = _con()
    con.executemany(
        "INSERT INTO gps_nuqta(hid,lat,lon,vaqt,acc) VALUES(?,?,?,?,?)",
        [(hid, float(p.get("lat")), float(p.get("lon")), str(p.get("vaqt") or "")[:19], float(p.get("acc") or 0))
         for p in points if p.get("lat") is not None and p.get("lon") is not None])
    con.commit()
    con.close()
    return len(points)


def gps_kunlik(hid, sana):
    """Bir kunlik nuqtalar (vaqt bo'yicha)."""
    con = _con()
    rows = con.execute(
        "SELECT lat,lon,vaqt,acc FROM gps_nuqta WHERE hid=? AND substr(vaqt,1,10)=? ORDER BY vaqt",
        (hid, str(sana)[:10])).fetchall()
    con.close()
    return [dict(r) for r in rows]


def _gps_dist_m(a, b):
    """Ikki nuqta orasidagi masofa (metr) — haversine."""
    R = 6371000.0
    la1, lo1, la2, lo2 = map(_math.radians, [a["lat"], a["lon"], b["lat"], b["lon"]])
    dla, dlo = la2 - la1, lo2 - lo1
    h = _math.sin(dla / 2) ** 2 + _math.cos(la1) * _math.cos(la2) * _math.sin(dlo / 2) ** 2
    return 2 * R * _math.asin(min(1, _math.sqrt(h)))


def _gps_min(t1, t2):
    from datetime import datetime
    try:
        d1 = datetime.fromisoformat(str(t1)[:19]); d2 = datetime.fromisoformat(str(t2)[:19])
        return (d2 - d1).total_seconds() / 60.0
    except Exception:
        return 0.0


def gps_stops(points, min_daq=5, radius_m=60):
    """To'xtashlar: bir joyda (radius ichida) min_daq daqiqadan ko'p turgan."""
    stops = []
    n = len(points); i = 0
    while i < n:
        j = i + 1
        while j < n and _gps_dist_m(points[i], points[j]) <= radius_m:
            j += 1
        dur = _gps_min(points[i]["vaqt"], points[j - 1]["vaqt"]) if j - 1 > i else 0
        if dur >= min_daq:
            seg = points[i:j]
            stops.append({
                "lat": sum(p["lat"] for p in seg) / len(seg),
                "lon": sum(p["lon"] for p in seg) / len(seg),
                "boshlanish": points[i]["vaqt"], "tugash": points[j - 1]["vaqt"],
                "daqiqa": round(dur)})
            i = j
        else:
            i += 1
    return stops


def gps_kunlik_xulosa(hid, sana):
    """Kunlik: nuqtalar + to'xtashlar + umumiy masofa."""
    pts = gps_kunlik(hid, sana)
    stops = gps_stops(pts)
    dist = 0.0
    for k in range(1, len(pts)):
        dist += _gps_dist_m(pts[k - 1], pts[k])
    return {"nuqtalar": pts, "toxtashlar": stops, "km": round(dist / 1000, 1), "soni": len(pts)}


# ================= TV DASHBOARD statistikasi =================
def dashboard_stats(today=None):
    """TV ekran uchun umumiy ko'rsatkichlar (ijara bo'limi)."""
    today = today or today_tk()
    d10 = str(today)[:10]
    oy = str(today)[:7]
    con = _con()
    bugun = con.execute(
        "SELECT COALESCE(SUM(summa),0) FROM tolovlar WHERE substr(sana,1,10)=?", (d10,)).fetchone()[0]
    oylik = con.execute(
        "SELECT COALESCE(SUM(summa),0) FROM tolovlar WHERE substr(sana,1,7)=?", (oy,)).fetchone()[0]
    oxirgi = con.execute(
        "SELECT t.summa AS s, t.sana AS sn, m.ism AS ism FROM tolovlar t "
        "LEFT JOIN mijozlar m ON m.id=t.mijoz_id WHERE substr(t.sana,1,10)=? "
        "ORDER BY t.id DESC LIMIT 8", (d10,)).fetchall()
    con.close()
    qd = qarzdorlar(today=today, bolim="ijara")          # faqat IJARA qarzlari
    qd_katta = sorted(qd, key=lambda x: -(x.get("qarz") or 0))
    # Sotuv bo'limi qarzi — alohida
    qd_sotuv = qarzdorlar(today=today, bolim="sotuv")
    sotuv_qarz = int(sum(x["qarz"] for x in qd_sotuv))
    omb = ombor_list()
    # Predoplatali (haqi bor) mijozlar — qolgan_qarz < 0
    _ms = mijozlar(today=today, bolim="ijara")
    _pre = sorted([m for m in _ms if (m.get("qolgan_qarz") or 0) < 0], key=lambda x: x.get("qolgan_qarz") or 0)
    predoplata_jami = int(sum(-(m.get("qolgan_qarz") or 0) for m in _pre))
    # 7 kunlik tushum
    import datetime as _dt
    _kunlar = ["Dush", "Sesh", "Chor", "Pay", "Jum", "Shan", "Yak"]
    _hafta = []
    _c2 = _con()
    for _i in range(6, -1, -1):
        _dd = today - _dt.timedelta(days=_i)
        _v = _c2.execute("SELECT COALESCE(SUM(summa),0) FROM tolovlar WHERE substr(sana,1,10)=?", (str(_dd)[:10],)).fetchone()[0]
        _hafta.append({"kun": _kunlar[_dd.weekday()], "summa": int(_v or 0)})
    _c2.close()
    _ij = int(sum((x.get("out") or 0) for x in omb))
    _jm = int(sum((x.get("total") or 0) for x in omb))
    try:
        jihoz_backfill_kunlik()
        jihoz_kunlik_saqla(_ij, _jm, sana=d10)
        _oylik = jihoz_oylik_foiz(6)
    except Exception:
        _oylik = []
    _sotuv_sorted = sorted(qd_sotuv, key=lambda x: -(x.get("qarz") or 0))
    return {
        "sana": d10,
        "predoplata_jami": predoplata_jami,
        "predoplata_soni": len(_pre),
        "predoplata": [{"ism": (m.get("mijoz") or m.get("ism") or "—"), "summa": int(-(m.get("qolgan_qarz") or 0))} for m in _pre[:8]],
        "hafta": _hafta,
        "bugun_tushum": int(bugun or 0),
        "oylik_tushum": int(oylik or 0),
        "jami_qarz": int(sum(x["qarz"] for x in qd)),
        "qarzdor_soni": len(qd),
        "sotuv_qarz": sotuv_qarz,
        "sotuv_soni": len(qd_sotuv),
        "over_soni": sum(1 for x in qd if x.get("over")),
        "top_qarzdor": [{"ism": x["ism"], "qarz": int(x["qarz"]), "over": bool(x.get("over"))} for x in qd_katta[:7]],
        "barcha_qarzdor": [{"ism": x["ism"], "tel": x.get("telefon"), "qarz": int(x["qarz"]),
                            "over": bool(x.get("over"))} for x in qd_katta],
        "barcha_qarzdor_sotuv": [{"ism": x["ism"], "qarz": int(x["qarz"]),
                                  "over": bool(x.get("over"))} for x in _sotuv_sorted],
        "jihoz_oylik": _oylik,
        "jihoz_ijarada": _ij,
        "jihoz_jami": _jm,
        "ombor": [{"name": x["name"], "out": int(x.get("out") or 0),
                   "omborda": int(x.get("omborda") or 0), "total": int(x.get("total") or 0)} for x in omb],
        "oxirgi_tolov": [{"ism": (r["ism"] or "—"), "summa": int(r["s"] or 0),
                          "vaqt": str(r["sn"])[11:16]} for r in oxirgi],
    }


# ================= PREDOPLATA (oldindan to'lov) =================
from datetime import timedelta as _timedelta


def predoplata_holati(mijoz_id, today=None):
    """Mijozning oldindan to'lov (kredit) holati.
    qoldiq = ortiqcha to'langan pul (kredit). kunlik = aktiv ijara kunlik summasi.
    qolgan_kun = qoldiq / kunlik. tugash = sana."""
    today = today or today_tk()
    d = mijoz_detail(mijoz_id, today)
    if not d:
        return None
    qq = d.get("qolgan_qarz", 0) or 0
    net = -qq                                 # net>0 = kredit (haqi), net<0 = qarz
    qoldiq = net if net > 0 else 0.0
    kunlik = 0.0
    for p in partiyalar_of(mijoz_id):
        h = partiya_hisob(p, today)
        if h["qolgan"] > 0:
            kunlik += h["qolgan"] * h["kunlik_narx"]
    qolgan_kun = None
    tugash = None
    if kunlik > 0:
        qolgan_kun = net / kunlik              # kredit tugasa 0 yoki manfiy (tugadi)
        tugash = (today + _timedelta(days=int(max(0, qolgan_kun)))).isoformat()
    return {"mijoz": d["mijoz"], "telefon": d.get("telefon"),
            "qoldiq": qoldiq, "kunlik": kunlik,
            "qolgan_kun": qolgan_kun, "tugash": tugash}


def predoplata_royxati(today=None):
    """Oldindan to'lov (krediti bor) mijozlar — qolgan kun bo'yicha (kam qolgan birinchi)."""
    today = today or today_tk()
    res = []
    belgililar = predoplata_idlar()
    for m in mijozlar(today=today):
        if m["id"] not in belgililar:            # faqat 'predoplata' belgili mijozlar
            continue
        h = predoplata_holati(m["id"], today)
        if h and h["qolgan_kun"] is not None:
            res.append({"id": m["id"], "mijoz": h["mijoz"], "telefon": h["telefon"],
                        "qoldiq": int(h["qoldiq"]), "kunlik": int(h["kunlik"]),
                        "qolgan_kun": h["qolgan_kun"], "tugash": h["tugash"]})
    res.sort(key=lambda x: x["qolgan_kun"])
    return res


def set_predoplata(mijoz_id, on):
    """Mijozni predoplata rejimiga qo'yish/olib tashlash."""
    con = _con()
    con.execute("UPDATE mijozlar SET predoplata=? WHERE id=?", (1 if on else 0, int(mijoz_id)))
    con.commit()
    con.close()
    return {"ok": True, "predoplata": bool(on)}


def predoplata_idlar():
    """Predoplata belgili mijoz id lari."""
    con = _con()
    try:
        rows = con.execute("SELECT id FROM mijozlar WHERE predoplata=1").fetchall()
    except Exception:
        rows = []
    con.close()
    return set(r[0] for r in rows)


def is_predoplata(mijoz_id):
    return int(mijoz_id) in predoplata_idlar()


# ============ OMBOR TARIXI — mahsulot bo'yicha (eski ma'lumotdan) ============
def mahsulot_royxati_tarix():
    """Tarix uchun barcha mahsulot nomlari (partiyalar + ombor)."""
    con = _con()
    rows = con.execute("SELECT DISTINCT mahsulot AS nom FROM partiyalar WHERE mahsulot IS NOT NULL AND mahsulot<>''").fetchall()
    con.close()
    nomlar = set(r["nom"] for r in rows)
    try:
        for n in ombor_names():
            nomlar.add(n)
    except Exception:
        pass
    return sorted(nomlar, key=lambda x: x.lower())


def mahsulot_harakati(nom, limit=800):
    """Bitta mahsulotning harakati: chiqdi (partiyalar) + qaytdi (qaytarishlar), mijoz+sana bilan."""
    con = _con()
    res = []
    rows = con.execute("""
        SELECT p.id AS pid, p.partiya_raqam AS praqam, p.miqdor AS miqdor,
               p.chiqgan_sana AS sana, p.brov_kim AS brov_kim, m.id AS mid, m.ism AS mijoz
        FROM partiyalar p LEFT JOIN mijozlar m ON p.mijoz_id=m.id
        WHERE p.mahsulot=?""", (nom,)).fetchall()
    for r in rows:
        res.append({"tur": "chiqdi", "sana": str(r["sana"])[:10], "miqdor": r["miqdor"],
                    "mijoz": r["mijoz"] or "—", "mijoz_id": r["mid"], "brov_kim": r["brov_kim"],
                    "id": r["pid"], "ref": "partiya", "praqam": r["praqam"]})
    rows = con.execute("""
        SELECT q.id AS qid, q.miqdor AS miqdor, q.qaytgan_sana AS sana,
               p.id AS pid, p.partiya_raqam AS praqam, p.brov_kim AS brov_kim, m.id AS mid, m.ism AS mijoz
        FROM qaytarishlar q
        JOIN partiyalar p ON q.partiya_id=p.id
        LEFT JOIN mijozlar m ON p.mijoz_id=m.id
        WHERE p.mahsulot=?""", (nom,)).fetchall()
    for r in rows:
        res.append({"tur": "qaytdi", "sana": str(r["sana"])[:10], "miqdor": r["miqdor"],
                    "mijoz": r["mijoz"] or "—", "mijoz_id": r["mid"], "brov_kim": r["brov_kim"],
                    "id": r["qid"], "ref": "qaytarish", "pid": r["pid"], "praqam": r["praqam"]})
    con.close()
    # Ombor tarixidan: spisat (writeoff) + yangi qo'shilgan (add)
    try:
        con2 = _con()
        rows = con2.execute(
            "SELECT id, tur, miqdor, izoh, ts FROM ombor_tarix WHERE mahsulot_nom=? AND tur IN ('writeoff','add')",
            (nom,)).fetchall()
        con2.close()
        for r in rows:
            res.append({"tur": ("spisat" if r["tur"] == "writeoff" else "yangi"),
                        "sana": str(r["ts"])[:10], "miqdor": r["miqdor"],
                        "mijoz": (r["izoh"] or "—"), "mijoz_id": None,
                        "id": r["id"], "ref": "ombor", "praqam": None,
                        "izoh": r["izoh"] or ""})
    except Exception:
        pass
    res.sort(key=lambda x: str(x["sana"]), reverse=True)
    return res[:limit]


def harakat_tahrir(ref, rid, miqdor=None, sana=None, nom=None):
    """Ombor tarixidagi bitta yozuvni tuzatish (chiqdi=partiya, qaytdi=qaytarish).
    nom berilsa — partiyaning mahsulot nomini o'zgartiradi (boshqa mahsulotga ko'chiradi)."""
    if ref == "ombor":
        return ombor_harakat_tahrir(rid, miqdor)
    if ref == "qaytarish":
        r = qaytarish_yangila(int(rid), miqdor=(float(miqdor) if miqdor not in (None, "") else None),
                              sana=(sana or None))
        try:
            ombor_recalc()
        except Exception:
            pass
        return {"ok": True}
    # chiqdi = partiya
    con = _con()
    p = con.execute("SELECT * FROM partiyalar WHERE id=?", (int(rid),)).fetchone()
    con.close()
    if not p:
        return {"ok": False, "xato": "topilmadi"}
    p = dict(p)
    ym = float(miqdor) if miqdor not in (None, "") else p["miqdor"]
    ys = sana or p["chiqgan_sana"]
    ynom = nom.strip() if (nom and nom.strip()) else p["mahsulot"]
    update_partiya(int(rid), ynom, ym, p["kunlik_narx"], ys)
    try:
        ombor_recalc()
    except Exception:
        pass
    return {"ok": True}


# ============ OMBOR NOMLARINI TUZATISH (mos kelmaganlarni birlashtirish) ============
def nomos_royxati(bolim=None):
    """Nomi ombordagi mahsulotga MOS KELMAGAN partiyalar. bolim berilsa — faqat o'sha bo'lim.
    Qaytadi: [{"nom","bolim","soni"}, ...] (o'chirilgan mijozlarniki kirmaydi)."""
    try:
        r = ombor_recalc()
        items = r.get("nomos", [])
        if bolim:
            b = _bl(bolim)
            items = [x for x in items if x.get("bolim") == b]
        return items
    except Exception:
        return []


def partiya_nom_almashtir(eski_nom, yangi_nom):
    """Notog'ri nomli partiyalarni to'g'ri nomga o'tkazadi (ombor bilan moslashadi)."""
    import re as _re
    eski = (eski_nom or "").strip()
    # nomos ro'yxatidagi " (ijara)" / " (sotuv)" qo'shimchasini olib tashlaymiz
    eski = _re.sub(r"\s*\((ijara|sotuv)\)\s*$", "", eski).strip()
    yangi = _re.sub(r"\s*\((ijara|sotuv)\)\s*$", "", (yangi_nom or "").strip()).strip()
    if not eski or not yangi:
        return {"ok": False, "xato": "nom"}
    con = _con()
    cur = con.execute("UPDATE partiyalar SET mahsulot=? WHERE mahsulot=?", (yangi, eski))
    n = cur.rowcount
    con.commit()
    con.close()
    try:
        ombor_recalc()
    except Exception:
        pass
    return {"ok": True, "soni": n}


# ============ MIJOZ OSTATKASI (hozir nima bor) — hisobot uchun ============
def mijoz_ostatka(mid):
    """Mijozda hozir arendada turgan BIZNIKI mahsulotlar (brovdan ayirilgan): [{nom, qolgan}]."""
    from collections import defaultdict
    agg = defaultdict(float)
    try:
        for p in partiyalar_of(mid):
            try:
                h = partiya_hisob(p)
            except Exception:
                continue
            q = h.get("qolgan", 0) or 0
            brov = float((p.get("brov_miqdor") if isinstance(p, dict) else None) or 0)
            real = q - brov
            if real < 0:
                real = 0
            nom = h.get("mahsulot") or (p.get("mahsulot") if isinstance(p, dict) else None) or "?"
            if real > 0:
                agg[nom] += real
    except Exception:
        pass
    return [{"nom": k, "qolgan": v} for k, v in agg.items() if v > 0]


def hammasi_ostatka_map(bolim="ijara"):
    """Hamma mijozning bizniki (brovdan ayirilgan) qoldig'i — BITTA so'rovda.
    Qaytaradi: {mijoz_id: {mahsulot: qoldiq}}. Hisobot ustunlari uchun yengil variant."""
    con = _con()
    rows = con.execute(
        "SELECT p.mijoz_id AS mid, p.mahsulot AS nom, "
        "  p.miqdor "
        "  - COALESCE((SELECT SUM(q.miqdor) FROM qaytarishlar q WHERE q.partiya_id=p.id),0) "
        "  - COALESCE(p.brov_miqdor,0) AS real "
        "FROM partiyalar p JOIN mijozlar m ON m.id=p.mijoz_id "
        "WHERE COALESCE(m.bolim,'ijara')=?", (bolim,)).fetchall()
    con.close()
    out = {}
    for r in rows:
        real = r["real"] or 0
        if real > 0:
            d = out.setdefault(r["mid"], {})
            nom = r["nom"] or "?"
            d[nom] = d.get(nom, 0) + real
    return out


def mijoz_brovdan(mid):
    """Mijozdagi brovga (brak) berilganlar: {kim: jami}."""
    from collections import defaultdict
    agg = defaultdict(float)
    try:
        for p in partiyalar_of(mid):
            pd = p if isinstance(p, dict) else dict(p)
            kim = (pd.get("brov_kim") or "").strip()
            bm = float(pd.get("brov_miqdor") or 0)
            if kim and bm > 0:
                agg[kim] += bm
    except Exception:
        pass
    return dict(agg)


def umumiy_brovdan(bolim=None):
    """Hamma mijozlarda brovga berilganlar jami: [{kim, jami}] (ko'pdan kamga)."""
    con = _con()
    if bolim:
        rows = con.execute("SELECT id FROM mijozlar WHERE COALESCE(bolim,'ijara')=?", (bolim,)).fetchall()
    else:
        rows = con.execute("SELECT id FROM mijozlar").fetchall()
    con.close()
    from collections import defaultdict
    agg = defaultdict(float)
    for r in rows:
        for kim, jami in mijoz_brovdan(r["id"]).items():
            agg[kim] += jami
    res = [{"kim": k, "jami": v} for k, v in agg.items() if v > 0]
    res.sort(key=lambda x: -x["jami"])
    return res


def _son_qisqa(v):
    v = float(v or 0)
    return str(int(v)) if v == int(v) else str(round(v, 1))


def mijoz_ostatka_str(mid):
    """Gorizontal matn: 'Lesa oyoq: 50 · Stoyka: 30 · Balka: 12' (ko'pdan kamga)."""
    items = mijoz_ostatka(mid)
    items.sort(key=lambda x: -x["qolgan"])
    return " · ".join(f"{x['nom']}: {_son_qisqa(x['qolgan'])}" for x in items)


def umumiy_ostatka(bolim=None):
    """Hamma mijozlarda hozir arendada turgan mahsulotlar jami: [{nom, qolgan}] (ko'pdan kamga)."""
    con = _con()
    if bolim:
        rows = con.execute("SELECT id FROM mijozlar WHERE COALESCE(bolim,'ijara')=?", (bolim,)).fetchall()
    else:
        rows = con.execute("SELECT id FROM mijozlar").fetchall()
    con.close()
    from collections import defaultdict
    agg = defaultdict(float)
    for r in rows:
        for it in mijoz_ostatka(r["id"]):
            agg[it["nom"]] += it["qolgan"]
    res = [{"nom": k, "qolgan": v} for k, v in agg.items() if v > 0]
    res.sort(key=lambda x: -x["qolgan"])
    return res


# ============ OMBOR TARIXI YOZUVINI TAHRIR / BEKOR (omborga qaytarish) ============
def ombor_harakat_bekor(tid):
    """Spisat/yangi yozuvni bekor qiladi — tovar omborga qaytadi (yoki olib tashlanadi)."""
    con = _con()
    r = con.execute("SELECT mahsulot_id, tur, miqdor FROM ombor_tarix WHERE id=?", (int(tid),)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "topilmadi"}
    pid, tur, miqdor = r["mahsulot_id"], r["tur"], float(r["miqdor"] or 0)
    mr = con.execute("SELECT total, out_qty FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if mr:
        total, out = float(mr["total"] or 0), float(mr["out_qty"] or 0)
        if tur == "writeoff":
            total += miqdor          # spisat bekor -> omborga qaytadi
        elif tur == "add":
            total = max(out, total - miqdor)   # yangi bekor -> olib tashlanadi (out dan kam bo'lmasin)
        con.execute("UPDATE ombor_mahsulot SET total=? WHERE id=?", (total, pid))
    con.execute("DELETE FROM ombor_tarix WHERE id=?", (int(tid),))
    con.commit()
    con.close()
    return {"ok": True}


def ombor_harakat_tahrir(tid, yangi_miqdor):
    """Spisat/yangi miqdorini o'zgartiradi — farqi omborga qaytadi/chiqadi."""
    yangi = int(round(float(yangi_miqdor or 0)))
    if yangi <= 0:
        return ombor_harakat_bekor(tid)
    con = _con()
    r = con.execute("SELECT mahsulot_id, tur, miqdor FROM ombor_tarix WHERE id=?", (int(tid),)).fetchone()
    if not r:
        con.close()
        return {"ok": False, "xato": "topilmadi"}
    pid, tur, eski = r["mahsulot_id"], r["tur"], float(r["miqdor"] or 0)
    mr = con.execute("SELECT total, out_qty FROM ombor_mahsulot WHERE id=?", (pid,)).fetchone()
    if mr:
        total, out = float(mr["total"] or 0), float(mr["out_qty"] or 0)
        if tur == "writeoff":
            total += (eski - yangi)     # kamaytirilsa -> omborga qaytadi
        elif tur == "add":
            total += (yangi - eski)
        total = max(out, total)
        con.execute("UPDATE ombor_mahsulot SET total=? WHERE id=?", (total, pid))
    con.execute("UPDATE ombor_tarix SET miqdor=? WHERE id=?", (yangi, int(tid)))
    con.commit()
    con.close()
    return {"ok": True}


# ============ ROLLAR VA RUXSATLAR (TEMIRCHI ijara jamoasi) ============
# Bosh adminlar — faqat shular: admin/xodim qo'shish, tasdiqlash, umumiy pul ko'rish
BOSH_ADMINLAR = {8125534634, 1596271}   # Mirfozil, Sherzod aka
# Adminlikdan/ruxsatdan olinadiganlar (init'da o'chiriladi) — masalan eski ega Umar
OLINGAN_XODIMLAR = {5808245573}   # eski ega Umar — adminlikdan olindi

def xodim_ochir(uid):
    """Xodim/adminni butunlay o'chiradi (ruxsat ham). Keyingi /start -> qayta ruxsat so'raydi."""
    try:
        con = _con()
        con.execute("DELETE FROM xodimlar WHERE id=?", (int(uid),))
        try:
            con.execute("DELETE FROM ruxsat_sorov WHERE uid=?", (int(uid),))
        except Exception:
            pass
        con.commit()
        con.close()
        return {"ok": True}
    except Exception:
        return {"ok": False}

MAJBURIY_KORUVCHI = {8188763949}   # doim koruvchi (tasdiq bosilsa ham o'zgarmaydi)

def rol_of(uid):
    try:
        if int(uid) in MAJBURIY_KORUVCHI:
            return "koruvchi"
    except Exception:
        pass
    try:
        con = _con()
        r = con.execute("SELECT rol FROM xodimlar WHERE id=?", (int(uid),)).fetchone()
        con.close()
        return (r["rol"] if r else None)
    except Exception:
        return None

def is_bosh_admin(uid):
    """Faqat Mirfozil va Sherzod aka — admin boshqaruvi + umumiy pul."""
    try:
        return int(uid) in BOSH_ADMINLAR
    except Exception:
        return False

def is_aloqa(uid):
    """Shahzod — faqat ko'rish + atchot + aloqa (pul/tovar/ombor yo'q)."""
    return rol_of(uid) == "aloqa"

def is_koruvchi(uid):
    """Faqat ko'ruvchi — hech nima o'zgartira olmaydi (faqat klient+ombor ko'radi)."""
    return rol_of(uid) == "koruvchi"

def is_perech(uid):
    """Buxgalter — faqat perechisleniya mijozlarni ko'radi (yozish yo'q)."""
    return rol_of(uid) == "perech"


def is_lyulka(uid):
    """Lyulka xodimi — faqat lyulka olgan mijozlar; hamma narsa ko'rinadi (pul ham), lekin yozolmaydi."""
    return rol_of(uid) == "lyulka"

def faqat_korish(uid):
    """Yozish/o'zgartirishga ruxsatsiz rollar (aloqa + koruvchi + perech + lyulka)."""
    return rol_of(uid) in ("aloqa", "koruvchi", "perech", "lyulka")

def pul_korsin(uid):
    """Umumiy pul (jami banner) faqat bosh adminlarga ko'rinadi."""
    return is_bosh_admin(uid)

def can_admin_boshqar(uid):
    """Admin/xodim qo'shish, tasdiqlash — faqat bosh adminlar."""
    return is_bosh_admin(uid)

def can_pul_qosh(uid):
    """To'lov/pul kiritish — aloqa/koruvchi uchun yo'q."""
    return not faqat_korish(uid)

def can_tovar_qosh(uid):
    """Mahsulot/partiya qo'shish — aloqa/koruvchi uchun yo'q."""
    return not faqat_korish(uid)

def can_ombor(uid):
    """Ombor (spisat/yangi/harakat) — aloqa/koruvchi uchun yo'q."""
    return not faqat_korish(uid)

def rollarni_seed():
    """TEMIRCHI jamoasi rollarini o'rnatadi (bir marta, mavjudini yangilaydi)."""
    jamoa = [
        (8125534634, "Mirfozil", "admin"),
        (1596271,    "Sherzod aka", "admin"),
        (6216686815, "Oybek", "xodim"),
        (5767710837, "Nurmuhammad", "xodim"),
        (7248142052, "Shahzod", "aloqa"),
        (8188763949, "Koruvchi hodim", "koruvchi"),
    ]
    con = _con()
    for uid, ism, rol in jamoa:
        ex = con.execute("SELECT id FROM xodimlar WHERE id=?", (uid,)).fetchone()
        if ex:
            con.execute("UPDATE xodimlar SET ism=COALESCE(ism,?), rol=? WHERE id=?", (ism, rol, uid))
        else:
            con.execute("INSERT INTO xodimlar (id, ism, rol, qoshgan_id, yaratilgan) VALUES (?,?,?,?,?)",
                        (uid, ism, rol, None, now_tk().isoformat()))
    # Olib tashlanadiganlar (eski ega Umar va h.k.)
    for _uid in OLINGAN_XODIMLAR:
        try:
            con.execute("DELETE FROM xodimlar WHERE id=?", (int(_uid),))
        except Exception:
            pass
    con.commit()
    con.close()


def mijoz_kunlik(mid):
    """Mijozda hozir turgan tovarlar bo'yicha kunlik ijara (qolgan * kunlik_narx yig'indisi)."""
    total = 0.0
    try:
        for p in partiyalar_of(mid):
            try:
                h = partiya_hisob(p)
            except Exception:
                continue
            total += (h.get("qolgan", 0) or 0) * (h.get("kunlik_narx", 0) or 0)
    except Exception:
        pass
    return round(total)


# ============ FAKTURA (perechisleniya mijozlar uchun) ============
FAKTURA_MXIK = "10701001012000000 - Қурилиш, ишлаб чиқариш учун ускуналар, асбоблар, қолиплар ва бошқа товарлар, қурилиш учун эҳтиёт қисмлар ва жиҳозларни ижарага бериш хизматлари"

_FAKTURA_NOMLAR = {
    "lyulka": "Аренда Строительная люлка",
    "lesa oyoq": "Аренда Хавоза",
    "oyoq 2m": "Аренда Монолитная леса 2 м",
    "oyoq 1.5m": "Аренда Монолитная леса 1,5 м",
    "qaychi 1.5m": "Аренда Монолит кайчи 1,5 м",
    "qaychi 2m": "Аренда Монолит кайчи 2 м",
    "univilka": "Аренда Унивилка",
    "soedinitel": "Аренда Соединитель",
    "rezba 1m": "Аренда Подёмный механизм",
    "tayrot": "Аренда Тайрот",
    "balka 3 m": "Аренда Балка 3 м",
}

def faktura_nom(nom):
    """Bot tovar nomini faktura nomiga o'giradi."""
    import re as _re
    key = (nom or "").strip().lower()
    if key in _FAKTURA_NOMLAR:
        return _FAKTURA_NOMLAR[key]
    m = _re.match(r'stoyka\s*([\d.,]+)\s*m', key)   # Stoyka X m
    if m:
        razmer = m.group(1).replace(",", ".")
        if razmer in ("1.2", "1,2"):
            return "Аренда Стойка 1.2 м"      # 1.2m alohida qoladi
        return "Аренда Стойка"                 # 4/4.5/5/5.5... hammasi bitta "Стойка"
    if key.startswith("stoyka"):
        return "Аренда Стойка"
    return "Аренда " + (nom or "").strip()   # ro'yxatda yo'q -> "Аренда " + o'zi

def faktura_data(mid, dan, gacha):
    """[dan..gacha]. Har QAYTGAN partiya alohida (o'z kuni bilan), qolgan ham alohida.
    Kun = _billable_days (chiqqan kun sanalmaydi). Bir xil (nom+kun) jamlanadi."""
    from collections import defaultdict
    try:
        dd = _pdate(str(dan)[:10]); dg = _pdate(str(gacha)[:10])
    except Exception:
        return []
    agg = defaultdict(lambda: {"soni": 0.0, "summa": 0.0})
    for p in partiyalar_of(mid):
        try:
            issue = _pdate(p["chiqgan_sana"]); daily = p["kunlik_narx"] or 0
            miqdor = p["miqdor"] or 0
        except Exception:
            continue
        boshi = issue if issue > dd else dd
        if boshi > dg:
            continue
        nom = (p.get("mahsulot") if isinstance(p, dict) else None) or "?"
        fn = faktura_nom(nom)
        rets = sorted(returns_for(p["id"]), key=lambda r: str(r.get("qaytgan_sana"))[:10])
        still = miqdor
        # davr boshigacha qaytganlar — hisobga olinmaydi
        for r in rets:
            try:
                if _pdate(r["qaytgan_sana"]) <= boshi:
                    still -= (r["miqdor"] or 0)
            except Exception:
                pass
        # davr ichida qaytganlar — har biri ALOHIDA (o'z kuni)
        for r in rets:
            try:
                rd = _pdate(r["qaytgan_sana"]); q = (r["miqdor"] or 0)
            except Exception:
                continue
            if rd <= boshi or rd > dg or q <= 0:
                continue
            kun = _billable_days(boshi, rd)
            if kun > 0:
                agg[(fn, kun)]["summa"] += q * daily * kun
                agg[(fn, kun)]["soni"] += q
            still -= q
        # hali chiqib turgan (yoki davrdan keyin qaytgan) — oxirgi sanagacha
        if still > 0:
            kun = _billable_days(boshi, dg)
            if kun > 0:
                agg[(fn, kun)]["summa"] += still * daily * kun
                agg[(fn, kun)]["soni"] += still
    res = []
    for (fn, kun), v in sorted(agg.items(), key=lambda x: (x[0][0], -x[0][1])):
        if round(v["summa"]) <= 0:
            continue
        res.append({"faktura_nom": fn, "kun": kun,
                    "soni": int(v["soni"]) if v["soni"] == int(v["soni"]) else round(v["soni"], 1),
                    "jami": round(v["summa"])})
    return res


# ================= MASHINA GPS (GoGPS) — o'z tariximiz =================
def _mgps_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mgps_nuqta(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vid INTEGER, nom TEXT, lat REAL, lon REAL,
        tezlik REAL, course INTEGER, ign INTEGER,
        vaqt TEXT, sana TEXT)""")
    con.execute("CREATE INDEX IF NOT EXISTS ix_mgps_vid_sana ON mgps_nuqta(vid,sana)")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_mgps_vid_vaqt ON mgps_nuqta(vid,vaqt)")
    con.execute("""CREATE TABLE IF NOT EXISTS mgps_hodisa(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vid INTEGER, nom TEXT, tur TEXT,
        tezlik REAL, lat REAL, lon REAL,
        vaqt TEXT, sana TEXT, created TEXT)""")


def _mgps_local(vaqt):
    """GoGPS RecordTime (UTC) -> Toshkent vaqti (datetime). +5 soat."""
    from datetime import datetime, timedelta
    try:
        dt = datetime.fromisoformat(str(vaqt).replace("Z", "")[:19])
        return dt + timedelta(hours=5)
    except Exception:
        return None


def mgps_nuqta_saqla(items):
    """items: [{vid,nom,lat,lon,tezlik,course,ign,vaqt(UTC RecordTime)}].
    Vaqt Toshkent vaqtiga o'tkazilib saqlanadi; (vid,vaqt) bo'yicha takror yozilmaydi."""
    if not items:
        return 0
    con = _con()
    _mgps_init(con)
    n = 0
    for p in items:
        if p.get("lat") is None or p.get("lon") is None or not p.get("vaqt"):
            continue
        loc = _mgps_local(p["vaqt"])
        if not loc:
            continue
        vaqt = loc.isoformat()[:19]
        sana = loc.date().isoformat()
        try:
            cur = con.execute(
                "INSERT OR IGNORE INTO mgps_nuqta(vid,nom,lat,lon,tezlik,course,ign,vaqt,sana) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (int(p["vid"]), p.get("nom"), float(p["lat"]), float(p["lon"]),
                 float(p.get("tezlik") or 0), int(p.get("course") or 0),
                 1 if p.get("ign") else 0, vaqt, sana))
            if cur.rowcount:
                n += 1
        except Exception:
            pass
    con.commit()
    con.close()
    return n


def mgps_kun(vid, sana):
    """Bir mashinaning bir kunlik nuqtalari (vaqt bo'yicha)."""
    con = _con()
    _mgps_init(con)
    rows = con.execute(
        "SELECT lat,lon,vaqt,tezlik,ign FROM mgps_nuqta WHERE vid=? AND sana=? ORDER BY vaqt",
        (int(vid), str(sana)[:10])).fetchall()
    con.close()
    return [dict(r) for r in rows]


def mgps_kunlik_xulosa(vid, sana):
    """Kunlik: nuqtalar + to'xtashlar + km + max/o'rtacha tezlik + harakat vaqti (daqiqa)."""
    pts = mgps_kun(vid, sana)
    stops = gps_stops(pts, min_daq=5, radius_m=60)
    dist = 0.0
    harakat_min = 0.0
    tezliklar = []
    for k in range(1, len(pts)):
        d = _gps_dist_m(pts[k - 1], pts[k])
        dist += d
        dm = _gps_min(pts[k - 1]["vaqt"], pts[k]["vaqt"])
        # harakat: tezlik > 3 km/soat (ikki nuqtaning o'rtachasi), katta tanaffuslar hisobga olinmaydi
        o_tez = ((pts[k - 1].get("tezlik") or 0) + (pts[k].get("tezlik") or 0)) / 2.0
        if o_tez > 3 and dm <= 10:
            harakat_min += dm
    for p in pts:
        if (p.get("tezlik") or 0) > 3:
            tezliklar.append(p["tezlik"])
    max_tez = round(max((p.get("tezlik") or 0) for p in pts)) if pts else 0
    ort_tez = round(sum(tezliklar) / len(tezliklar)) if tezliklar else 0
    return {
        "nuqtalar": pts,
        "toxtashlar": stops,
        "km": round(dist / 1000, 1),
        "max_tezlik": max_tez,
        "ort_tezlik": ort_tez,
        "harakat_min": round(harakat_min),
        "soni": len(pts),
    }


def mgps_hodisa_qosh(vid, nom, tur, tezlik, lat, lon, vaqt):
    """Tezlik buzilishi va boshqa hodisalarni saqlaydi (vaqt — UTC RecordTime)."""
    con = _con()
    _mgps_init(con)
    loc = _mgps_local(vaqt)
    v = loc.isoformat()[:19] if loc else str(vaqt)[:19]
    sana = loc.date().isoformat() if loc else today_tk().isoformat()
    con.execute(
        "INSERT INTO mgps_hodisa(vid,nom,tur,tezlik,lat,lon,vaqt,sana,created) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (int(vid), nom, tur, float(tezlik or 0), float(lat), float(lon),
         v, sana, now_tk().isoformat()))
    con.commit()
    con.close()


def mgps_hodisalar(sana=None, vid=None):
    """Hodisalar ro'yxati (bir kun, ixtiyoriy bitta mashina)."""
    con = _con()
    _mgps_init(con)
    sana = str(sana or today_tk().isoformat())[:10]
    if vid is not None:
        rows = con.execute(
            "SELECT * FROM mgps_hodisa WHERE sana=? AND vid=? ORDER BY vaqt DESC",
            (sana, int(vid))).fetchall()
    else:
        rows = con.execute(
            "SELECT * FROM mgps_hodisa WHERE sana=? ORDER BY vaqt DESC", (sana,)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def mgps_tozala(kun=14):
    """Eski nuqtalarni o'chiradi (bazani cheklab turish uchun)."""
    from datetime import timedelta
    chegara = (today_tk() - timedelta(days=int(kun))).isoformat()
    con = _con()
    _mgps_init(con)
    con.execute("DELETE FROM mgps_nuqta WHERE sana < ?", (chegara,))
    con.execute("DELETE FROM mgps_hodisa WHERE sana < ?", (chegara,))
    con.commit()
    con.close()


def mgps_kun_statlar(sana=None):
    """Barcha mashinalar uchun bir kunlik qisqa stat: {vid: {km, max_tezlik, harakat_min}}."""
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con()
    _mgps_init(con)
    rows = con.execute(
        "SELECT vid,lat,lon,vaqt,tezlik FROM mgps_nuqta WHERE sana=? ORDER BY vid,vaqt",
        (sana,)).fetchall()
    con.close()
    byvid = {}
    for r in rows:
        byvid.setdefault(r["vid"], []).append(dict(r))
    res = {}
    for vid, pts in byvid.items():
        dist = 0.0
        harakat = 0.0
        for k in range(1, len(pts)):
            dist += _gps_dist_m(pts[k - 1], pts[k])
            dm = _gps_min(pts[k - 1]["vaqt"], pts[k]["vaqt"])
            ot = ((pts[k - 1].get("tezlik") or 0) + (pts[k].get("tezlik") or 0)) / 2.0
            if ot > 3 and dm <= 10:
                harakat += dm
        mx = max((p.get("tezlik") or 0) for p in pts) if pts else 0
        res[vid] = {"km": round(dist / 1000, 1), "max_tezlik": round(mx), "harakat_min": round(harakat)}
    return res


# ============ JIHOZ BANDLIGI — kunlik snapshot + oylik foiz ============
def _jk_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS jihoz_kunlik(
        sana TEXT PRIMARY KEY, ijarada INTEGER, jami INTEGER)""")


def jihoz_kunlik_saqla(ijarada, jami, sana=None):
    sana = str(sana or today_tk().isoformat())[:10]
    con = _con(); _jk_init(con)
    con.execute("INSERT OR REPLACE INTO jihoz_kunlik(sana,ijarada,jami) VALUES(?,?,?)",
                (sana, int(ijarada or 0), int(jami or 0)))
    con.commit(); con.close()


def jihoz_backfill_kunlik():
    """ombor_tarix dan o'tgan kunlardagi 'ijarada' ni tiklab jihoz_kunlik ga yozadi (bir marta)."""
    try:
        if get_sozlama("jihoz_bf_v1") == "1":
            return
    except Exception:
        pass
    from datetime import date, timedelta
    con = _con(); _jk_init(con)
    try:
        try:
            prods = con.execute("SELECT id,total FROM ombor_mahsulot WHERE bolim='ijara'").fetchall()
        except Exception:
            prods = con.execute("SELECT id,total FROM ombor_mahsulot").fetchall()
        totals = {p["id"]: (p["total"] or 0) for p in prods}
        jami = sum(totals.values())
        if jami <= 0:
            con.close(); return
        try:
            rows = con.execute("SELECT mahsulot_id,ombor_after,ts FROM ombor_tarix WHERE bolim='ijara' ORDER BY ts").fetchall()
        except Exception:
            rows = con.execute("SELECT mahsulot_id,ombor_after,ts FROM ombor_tarix ORDER BY ts").fetchall()
        if not rows:
            con.close(); return
        have = set(r[0] for r in con.execute("SELECT sana FROM jihoz_kunlik").fetchall())
        per_out = {pid: 0 for pid in totals}
        n = len(rows); ri = 0
        start = date.fromisoformat(str(rows[0]["ts"])[:10])
        end = today_tk() - timedelta(days=1)
        d = start
        while d <= end:
            ds = d.isoformat()
            while ri < n and str(rows[ri]["ts"])[:10] <= ds:
                r = rows[ri]; pid = r["mahsulot_id"]
                if pid in totals:
                    per_out[pid] = max(0, totals[pid] - (r["ombor_after"] or 0))
                ri += 1
            if ds not in have:
                con.execute("INSERT OR IGNORE INTO jihoz_kunlik(sana,ijarada,jami) VALUES(?,?,?)",
                            (ds, int(sum(per_out.values())), int(jami)))
            d += timedelta(days=1)
        con.commit()
    finally:
        con.close()
    try:
        set_sozlama("jihoz_bf_v1", "1")
    except Exception:
        pass


def jihoz_oylik_foiz(oylar=6):
    con = _con(); _jk_init(con)
    rows = con.execute(
        "SELECT substr(sana,1,7) AS oy, "
        "AVG(CASE WHEN jami>0 THEN ijarada*100.0/jami ELSE 0 END) AS f "
        "FROM jihoz_kunlik GROUP BY oy ORDER BY oy").fetchall()
    con.close()
    out = [{"oy": r["oy"], "foiz": int(round(r["f"] or 0))} for r in rows]
    return out[-int(oylar):]


def mijoz_davr(mijoz_id, dan, gacha):
    """Davr (akt-sverka) hisoboti: boshlang'ich qarz (dan kunigacha),
    [dan..gacha] oralig'idagi harakatlar (chiqish/qaytarish/to'lov/qo'shimcha),
    va yakuniy qarz (gacha kunigacha)."""
    import datetime as _dt
    d1 = _dt.date.fromisoformat(str(dan)[:10])
    d2 = _dt.date.fromisoformat(str(gacha)[:10])
    if d2 < d1:
        d1, d2 = d2, d1
    oldin = d1 - _dt.timedelta(days=1)
    bosh = mijoz_detail(mijoz_id, today=oldin, kesim=True)   # davr boshidagi holat
    full = mijoz_detail(mijoz_id, today=d2, kesim=True)      # gacha kungacha barcha yozuvlar
    if not full:
        return None
    lo, hi = d1.isoformat(), d2.isoformat()

    def _in(s):
        s = str(s)[:10]
        return lo <= s <= hi

    chiqishlar = []
    for p in full.get("partiyalar", []):
        if _in(p.get("chiqgan_sana")):
            chiqishlar.append({
                "sana": str(p["chiqgan_sana"])[:10],
                "partiya_raqam": p.get("partiya_raqam"),
                "mahsulot": p.get("mahsulot"),
                "miqdor": p.get("miqdor"),
                "birlik": p.get("birlik") or "ta",
                "kunlik_narx": p.get("kunlik_narx"),
                "manzil": p.get("manzil"),
                "brov_kim": p.get("brov_kim"),
            })
    chiqishlar.sort(key=lambda x: x["sana"])

    qaytarishlar = []
    for p in full.get("partiyalar", []):
        for r in p.get("qaytarishlar", []):
            if _in(r.get("qaytgan_sana")):
                qaytarishlar.append({
                    "sana": str(r["qaytgan_sana"])[:10],
                    "partiya_raqam": p.get("partiya_raqam"),
                    "mahsulot": p.get("mahsulot"),
                    "miqdor": r.get("miqdor"),
                    "birlik": p.get("birlik") or "ta",
                    "brov_kim": p.get("brov_kim"),
                })
    qaytarishlar.sort(key=lambda x: x["sana"])

    tolovlar = [{"sana": str(t["sana"])[:10], "summa": t["summa"], "izoh": t.get("izoh")}
                for t in full.get("tolovlar", []) if _in(t.get("sana"))]
    tolovlar.sort(key=lambda x: x["sana"])

    qoshimcha = [{"sana": str(q["sana"])[:10], "tur": q["tur"], "summa": q["summa"]}
                 for q in full.get("qoshimcha", []) if _in(q.get("sana"))]
    qoshimcha.sort(key=lambda x: x["sana"])

    return {
        "mijoz": full.get("mijoz"),
        "telefon": full.get("telefon"),
        "adres": full.get("adres"),
        "dan": lo, "gacha": hi,
        "boshlang_qarz": round((bosh or {}).get("qolgan_qarz", 0) or 0),
        "oxirgi_qarz": round(full.get("qolgan_qarz", 0) or 0),
        "chiqishlar": chiqishlar,
        "qaytarishlar": qaytarishlar,
        "tolovlar": tolovlar,
        "qoshimcha": qoshimcha,
        "tolangan_davr": round(sum(t["summa"] for t in tolovlar)),
    }


def mgps_davr_xulosa(vid, dan, gacha):
    """Oraliq (dan..gacha) bo'yicha: har kun marshruti alohida segment,
    jami km / harakat vaqti / max tezlik, va har kunning km taqsimoti."""
    import datetime as _dt
    d1 = _dt.date.fromisoformat(str(dan)[:10])
    d2 = _dt.date.fromisoformat(str(gacha)[:10])
    if d2 < d1:
        d1, d2 = d2, d1
    if (d2 - d1).days > 92:
        d1 = d2 - _dt.timedelta(days=92)   # ko'pi bilan ~3 oy
    segmentlar = []
    kunlar = []
    km = 0.0
    hmin = 0.0
    mx = 0
    soni = 0
    d = d1
    while d <= d2:
        s = d.isoformat()
        x = mgps_kunlik_xulosa(vid, s)
        kkm = x.get("km", 0) or 0
        km += kkm
        hmin += x.get("harakat_min", 0) or 0
        mx = max(mx, x.get("max_tezlik", 0) or 0)
        soni += x.get("soni", 0) or 0
        pts = x.get("nuqtalar") or []
        if len(pts) > 1:
            segmentlar.append(pts)
        kunlar.append({"sana": s, "km": round(kkm, 1)})
        d += _dt.timedelta(days=1)
    return {
        "davr": True,
        "dan": d1.isoformat(), "gacha": d2.isoformat(),
        "km": round(km, 1),
        "harakat_min": round(hmin),
        "max_tezlik": mx,
        "soni": soni,
        "segmentlar": segmentlar,
        "kunlar": kunlar,
    }


# ================= SARDOR (AI telefon operatori) =================
# Mini App'da 🟢/🟡/🔴 tugma → navbatga yoziladi → ofis kompyuteridagi ishchi
# (sardor_ishchi.py) navbatdan olib qo'ng'iroq qiladi → natijani qaytaradi.
SARDOR_DARAJALAR = ("yashil", "sariq", "qizil")


def _sardor_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS sardor_qongiroq (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mijoz_id INTEGER NOT NULL, telefon TEXT NOT NULL, daraja TEXT NOT NULL,
        holat TEXT NOT NULL DEFAULT 'navbat',
        kontekst TEXT, natija TEXT, kim_uid INTEGER,
        yaratilgan TEXT NOT NULL, yangilangan TEXT)""")


def sardor_kalit():
    """Ishchi (kompyuter) uchun maxfiy kalit. Birinchi marta avtomatik yaratiladi."""
    k = get_sozlama("sardor_kalit")
    if not k:
        import secrets
        k = secrets.token_urlsafe(24)
        set_sozlama("sardor_kalit", k)
    return k


def sardor_tel(t):
    d = "".join(c for c in str(t or "") if c.isdigit())
    if len(d) == 9:
        d = "998" + d
    return d if len(d) == 12 and d.startswith("998") else None


def sardor_kontekst(mijoz_id):
    d = mijoz_detail(mijoz_id)
    if not d:
        return None
    ohirgi_tolov = None
    tl = [t for t in (d.get("tolovlar") or []) if (t.get("summa") or 0) > 0]
    if tl:
        t = max(tl, key=lambda x: str(x.get("sana") or ""))
        ohirgi_tolov = {"sana": str(t.get("sana"))[:10], "summa": round(t.get("summa") or 0)}
    vada = [e for e in (d.get("eslatmalar") or [])]
    return {
        "ism": d.get("mijoz"),
        "qarz": round(d.get("qolgan_qarz") or 0),
        "kunlik": round(d.get("kunlik") or 0),
        "tolov_turi": d.get("tolov_turi"),
        "mahsulotlar": [{"mahsulot": q["mahsulot"], "soni": q["qolgan"], "birlik": q.get("birlik") or "ta",
                         "manzil": ", ".join(q.get("manzillar") or [])}
                        for q in (d.get("qolganlar") or []) if q.get("qolgan", 0) > 0],
        "ohirgi_tolov": ohirgi_tolov,
        "vadalar": [{"sana": str(e.get("vada_sana"))[:10], "izoh": e.get("izoh")} for e in vada][-3:],
        "bugun": today_tk().isoformat(),
    }


def sardor_qosh(mijoz_id, telefon, daraja, kim_uid=None):
    if daraja not in SARDOR_DARAJALAR:
        return {"ok": False, "xato": "Daraja noto'g'ri"}
    tel = sardor_tel(telefon)
    if not tel:
        return {"ok": False, "xato": "Telefon raqam noto'g'ri (998XXXXXXXXX bo'lishi kerak)"}
    kon = sardor_kontekst(mijoz_id)
    if not kon:
        return {"ok": False, "xato": "Mijoz topilmadi"}
    import json as _j
    con = _con()
    _sardor_init(con)
    bor = con.execute("SELECT id FROM sardor_qongiroq WHERE mijoz_id=? AND holat IN ('navbat','jarayonda')",
                      (mijoz_id,)).fetchone()
    if bor:
        con.close()
        return {"ok": False, "xato": "Bu mijozga qo'ng'iroq allaqachon navbatda"}
    cid = con.execute("""INSERT INTO sardor_qongiroq (mijoz_id, telefon, daraja, kontekst, kim_uid, yaratilgan)
        VALUES (?,?,?,?,?,?)""", (mijoz_id, tel, daraja, _j.dumps(kon, ensure_ascii=False), kim_uid,
                                  now_tk().isoformat())).lastrowid
    navbat = con.execute("SELECT COUNT(*) FROM sardor_qongiroq WHERE holat='navbat'").fetchone()[0]
    con.commit()
    con.close()
    return {"ok": True, "id": cid, "navbat": navbat}


def sardor_navbat_ol():
    """Ishchi uchun: eng eski navbatdagini olib 'jarayonda' qiladi. 20 daqiqadan oshgan osilganlar — xato."""
    import json as _j
    from datetime import timedelta
    con = _con()
    _sardor_init(con)
    eski = (now_tk() - timedelta(minutes=20)).isoformat()
    con.execute("UPDATE sardor_qongiroq SET holat='xato', yangilangan=? WHERE holat='jarayonda' AND yangilangan<?",
                (now_tk().isoformat(), eski))
    r = con.execute("SELECT * FROM sardor_qongiroq WHERE holat='navbat' ORDER BY id LIMIT 1").fetchone()
    if not r:
        con.commit(); con.close()
        return None
    con.execute("UPDATE sardor_qongiroq SET holat='jarayonda', yangilangan=? WHERE id=?",
                (now_tk().isoformat(), r["id"]))
    con.commit()
    con.close()
    j = dict(r)
    j["kontekst"] = _j.loads(j["kontekst"] or "{}")
    return j


def sardor_natija(cid, natija):
    import json as _j
    con = _con()
    _sardor_init(con)
    r = con.execute("SELECT * FROM sardor_qongiroq WHERE id=?", (cid,)).fetchone()
    if not r:
        con.close()
        return None
    holat = "tugadi" if (natija or {}).get("javob_berdi") else "javobsiz"
    con.execute("UPDATE sardor_qongiroq SET holat=?, natija=?, yangilangan=? WHERE id=?",
                (holat, _j.dumps(natija or {}, ensure_ascii=False), now_tk().isoformat(), cid))
    con.commit()
    con.close()
    j = dict(r)
    j["holat"] = holat
    return j


def sardor_tarix(mijoz_id, limit=10):
    import json as _j
    con = _con()
    _sardor_init(con)
    rows = con.execute("SELECT id, telefon, daraja, holat, natija, yaratilgan, yangilangan FROM sardor_qongiroq "
                       "WHERE mijoz_id=? ORDER BY id DESC LIMIT ?", (mijoz_id, limit)).fetchall()
    con.commit()
    con.close()
    out = []
    for r in rows:
        x = dict(r)
        try:
            x["natija"] = _j.loads(x["natija"]) if x["natija"] else None
        except Exception:
            x["natija"] = None
        out.append(x)
    return out


# ---- Sardor ishchisini (kompyuterni) ulash: kompyuter o'z kalitini yaratadi, ega Telegram'da ruxsat beradi
def _sjson(kalit, default):
    import json as _j
    try:
        return _j.loads(get_sozlama(kalit) or "") or default
    except Exception:
        return default


def sardor_juft_sorov(kalit_hash, nom):
    import json as _j, random
    kut = _sjson("sardor_kutish", {})
    for kod, v in kut.items():
        if v.get("hash") == kalit_hash:
            return kod, False
    kod = f"{random.randint(0, 999999):06d}"
    kut = dict(list(kut.items())[-4:])
    kut[kod] = {"hash": kalit_hash, "nom": str(nom or "")[:60], "vaqt": now_tk().isoformat()}
    set_sozlama("sardor_kutish", _j.dumps(kut))
    return kod, True


def sardor_juft_tasdiq(kod):
    import json as _j
    kut = _sjson("sardor_kutish", {})
    v = kut.pop(kod, None)
    if not v:
        return None
    rux = _sjson("sardor_ruxsat", [])
    if v["hash"] not in rux:
        rux.append(v["hash"])
    set_sozlama("sardor_ruxsat", _j.dumps(rux[-5:]))
    set_sozlama("sardor_kutish", _j.dumps(kut))
    return v


def sardor_kalit_ok(kalit):
    import hashlib, hmac as _h
    if not kalit:
        return False
    h = hashlib.sha256(kalit.encode()).hexdigest()
    if any(_h.compare_digest(h, x) for x in _sjson("sardor_ruxsat", [])):
        return True
    k = get_sozlama("sardor_kalit")
    return bool(k) and _h.compare_digest(kalit, k)


def mijoz_nusxa(mijoz_id):
    """Mijozni HAMMA ma'lumoti bilan nusxalaydi (yangi mijoz yaratadi):
    zakaz, partiya, qaytarish, to'lov, qo'shimcha, eslatma, qayd, brov — barchasi.
    Ichki bog'lanishlar (zakaz_id, partiya_id, brov_id) to'g'ri qayta ulanadi.
    Yangi mijoz id qaytaradi (yoki None)."""
    import secrets as _sec
    con = _con()
    src = con.execute("SELECT * FROM mijozlar WHERE id=?", (mijoz_id,)).fetchone()
    if not src:
        con.close()
        return None

    def _cols(t):
        return [r[1] for r in con.execute("PRAGMA table_info(%s)" % t).fetchall()]

    def _copy(table, row, overrides):
        cols = [c for c in _cols(table) if c != "id"]
        keys = row.keys()
        vals = [overrides[c] if c in overrides else (row[c] if c in keys else None) for c in cols]
        q = "INSERT INTO %s (%s) VALUES (%s)" % (table, ",".join(cols), ",".join("?" * len(cols)))
        return con.execute(q, vals).lastrowid

    try:
        # 1) Mijozning o'zi
        ov = {"ism": (src["ism"] or "Mijoz") + " (nusxa)", "yaratilgan": now_tk().isoformat()}
        if "token" in src.keys():
            ov["token"] = _sec.token_urlsafe(9)
        yangi = _copy("mijozlar", src, ov)

        # 2) Zakazlar (eski id -> yangi id)
        zmap = {}
        for z in con.execute("SELECT * FROM zakazlar WHERE mijoz_id=?", (mijoz_id,)).fetchall():
            zmap[z["id"]] = _copy("zakazlar", z, {"mijoz_id": yangi})

        # 3) Partiyalar (zakaz_id qayta ulanadi)
        pmap = {}
        for p in con.execute("SELECT * FROM partiyalar WHERE mijoz_id=?", (mijoz_id,)).fetchall():
            o = {"mijoz_id": yangi}
            if "zakaz_id" in p.keys() and p["zakaz_id"] in zmap:
                o["zakaz_id"] = zmap[p["zakaz_id"]]
            pmap[p["id"]] = _copy("partiyalar", p, o)

        # 4) Qaytarishlar (partiya_id qayta ulanadi)
        for pid_old, pid_new in pmap.items():
            for q in con.execute("SELECT * FROM qaytarishlar WHERE partiya_id=?", (pid_old,)).fetchall():
                _copy("qaytarishlar", q, {"partiya_id": pid_new})

        # 5) mijoz_id bo'yicha oddiy jadvallar
        for table in ("tolovlar", "qoshimcha", "eslatmalar", "qaydlar"):
            try:
                for r in con.execute("SELECT * FROM %s WHERE mijoz_id=?" % table, (mijoz_id,)).fetchall():
                    _copy(table, r, {"mijoz_id": yangi})
            except Exception:
                pass

        # 6) Brovlar (+ brov_qaytarish)
        try:
            for b in con.execute("SELECT * FROM brovlar WHERE mijoz_id=?", (mijoz_id,)).fetchall():
                nb = _copy("brovlar", b, {"mijoz_id": yangi})
                for bq in con.execute("SELECT * FROM brov_qaytarish WHERE brov_id=?", (b["id"],)).fetchall():
                    _copy("brov_qaytarish", bq, {"brov_id": nb})
        except Exception:
            pass

        con.commit()
    except Exception:
        con.rollback()
        con.close()
        raise
    con.close()
    return yangi


def ostatka_sana(sana):
    """Berilgan sana (YYYY-MM-DD) OXIRIDA omborda qolgan son — har bir material uchun.
    omborda = jami(egalik) - arendada(o'sha sanagacha chiqib, hali qaytmagan)."""
    kun = str(sana)[:10]
    con = _con()
    mats = con.execute(
        "SELECT name, total, donasi FROM ombor_mahsulot WHERE total > 0 ORDER BY sort_order, name").fetchall()
    parts = con.execute("SELECT id, mahsulot, miqdor, chiqgan_sana FROM partiyalar").fetchall()
    rets = con.execute("SELECT partiya_id, miqdor, qaytgan_sana FROM qaytarishlar").fetchall()
    con.close()
    pkey, issued = {}, {}
    for p in parts:
        k = _ombor_norm(p["mahsulot"])
        pkey[p["id"]] = k
        if p["chiqgan_sana"] and str(p["chiqgan_sana"])[:10] <= kun:
            issued[k] = issued.get(k, 0) + (p["miqdor"] or 0)
    returned = {}
    for r in rets:
        if r["qaytgan_sana"] and str(r["qaytgan_sana"])[:10] <= kun:
            k = pkey.get(r["partiya_id"])
            if k is not None:
                returned[k] = returned.get(k, 0) + (r["miqdor"] or 0)
    out = []
    for m in mats:
        k = _ombor_norm(m["name"])
        arend = (issued.get(k, 0) or 0) - (returned.get(k, 0) or 0)
        if arend < 0:
            arend = 0
        out.append({"nom": m["name"], "jami": m["total"] or 0,
                    "arendada": arend, "omborda": (m["total"] or 0) - arend,
                    "donasi": (m["donasi"] or 0) if "donasi" in m.keys() else 0})
    return out
