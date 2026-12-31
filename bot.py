"""Ijara hisobi — Telegram bot."""
import os
import re
import asyncio
import logging
from io import BytesIO
from datetime import date
from dotenv import load_dotenv
from aiohttp import web as aioweb
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo, InputFile,
    BotCommand, BotCommandScopeChat,
)
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters,
)

import db
import ai
import logic
import excel
import sms
from miniapp import make_web_app

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("arenda")

APP_VERSION = "104"

# Pul yig'ish tekshiruvi: har kuni shu soatdan keyin (Toshkent), qayta eslatma orasidagi kunlar
YIGISH_SOAT = int(os.getenv("YIGISH_SOAT", "9"))
QAYTA_ESLAT_KUN = int(os.getenv("QAYTA_ESLAT_KUN", "7"))


def som(n):
    return f"{round(n):,}".replace(",", " ")


def son(n):
    n = float(n)
    return str(int(n)) if n == int(n) else str(n)


def _malumot_text(d):
    lines = [f"👤 *{d['mijoz']}*"]
    if d.get("kesim_sana"):
        k = d["kesim_sana"].split("-")
        lines.append(f"📆 _{k[2]}.{k[1]}.{k[0]} holatiga_")
    if d.get("telefon"):
        lines.append(f"📞 {d['telefon']}")
    if d.get("adres"):
        lines.append(f"📍 {d['adres']}")
    ps = d.get("partiyalar") or []
    if ps:
        lines.append("\n📦 *Olgan mahsulotlar:*")
        for p in ps:
            holat = f"qolgan {son(p['qolgan'])}" if p["qolgan"] > 0 else "to'liq qaytgan ✓"
            lines.append(f"{p['partiya_raqam']}) {son(p['miqdor'])} ta {p['mahsulot']} · {holat} · kuniga {som(p['kunlik_narx'])}")
    lines.append(f"\n🧮 Hisoblangan: {som(d['hisoblangan'])} so'm")
    if d.get("yolkira"):
        lines.append(f"🚚 Yo'lkira: {som(d['yolkira'])} so'm")
    if d.get("remont"):
        lines.append(f"🔧 Remont: {som(d['remont'])} so'm")
    if d.get("tolangan"):
        lines.append(f"💵 To'langan: {som(d['tolangan'])} so'm")
    qq = d["qolgan_qarz"]
    if qq >= 0:
        lines.append(f"💰 *Qolgan qarz: {som(qq)} so'm*")
    else:
        lines.append(f"💰 *{som(-qq)} so'm — mijozning haqi bor*")
    return "\n".join(lines)


def ruxsat(uid):
    return db.is_allowed(uid)


def _haydovchi_matni(uid):
    vz = db.haydovchi_vazifalari(uid)
    url = webapp_url() or ""
    base = url.split("?")[0].rstrip("/")
    if not vz:
        return "🚚 Salom! Sizda hozircha yangi zakaz yo'q.\n\nYangi zakaz kelsa shu yerga xabar beraman."
    lines = [f"🚚 *Sizdagi zakazlar* ({len(vz)} ta)\n"]
    for v in vz:
        tur = "📥 Olib kelish" if v["tur"] == "olib_kelish" else "📤 Yetkazish"
        holat = "🟡 yangi" if v["holat"] == "yangi" else "🔵 yo'lda"
        lines.append(f"{tur} · {holat}\n👤 {v['mijoz']}"
                     + (f"\n📍 {v['manzil']}" if v.get("manzil") else "")
                     + f"\n👉 {base}/v/{v['token']}\n")
    return "\n".join(lines)


async def guard(update: Update):
    uid = update.effective_user.id
    if not db.is_allowed(uid) and db.haydovchi_bormi(uid):
        await update.message.reply_text(_haydovchi_matni(uid), parse_mode="Markdown",
                                        disable_web_page_preview=True)
        return False
    if not db.is_allowed(uid):
        await update.message.reply_text(
            "Kechirasiz, bu korxona boti. 🔒\n\n"
            f"Sizning ID: `{uid}`\n"
            "Bu raqamni adminga yuboring — u sizni qo'shadi.",
            parse_mode="Markdown",
        )
        return False
    return True


async def admin_guard(update: Update):
    if not await guard(update):
        return False
    if not db.is_admin(update.effective_user.id):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return False
    return True


def webapp_url():
    if os.getenv("WEBAPP_URL"):
        base = os.environ["WEBAPP_URL"].rstrip("/")
    else:
        dom = os.getenv("RAILWAY_PUBLIC_DOMAIN")
        base = f"https://{dom}" if dom else "https://byudjetbot-production.up.railway.app"
    if not base:
        return None
    return f"{base}{'&' if '?' in base else '?'}v={APP_VERSION}"


# ---------- Javob formatlari ----------
def fmt(res):
    if not res.get("ok"):
        return res.get("xato", "Xatolik"), None
    if res["amal"] == "malumot":
        return _malumot_text(res["detail"]), None
    if res["amal"] == "eslatma":
        text = (f"✅ Eslatma qo'shildi\n\n👤 *{res['mijoz']}*\n📝 «{res['izoh']}»\n"
                f"📅 Va'da: {res['vada_sana']}\n⏰ O'sha kuni 11:00 da eslataman.")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"dele:{res['eslatma_id']}")]])
        return text, kb
    if res["amal"] == "chiqish":
        tuz = res.get("tuzatildi")
        nota = f"\n✏️ _«{tuz[0]}» → «{tuz[1]}» deb to'g'rilandi_" if tuz else ""
        text = (f"✅ *{res['mijoz']}* — {res['raqam']}-partiya ochildi\n\n"
                f"📦 {son(res['miqdor'])} ta {res['mahsulot']}\n"
                f"💵 kuniga {som(res['kunlik_narx'])} so'm\n📅 {res['sana']}{nota}")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"delp:{res['partiya_id']}")]])
        return text, kb
    if res["amal"] == "tolov":
        izoh = f" ({res['izoh']})" if res.get("izoh") else ""
        qq = res["qolgan_qarz"]
        holat = f"💰 Qolgan qarz: {som(qq)} so'm" if qq >= 0 else f"💰 {som(-qq)} so'm — mijozning haqi bor (ortiqcha to'ladi)"
        text = (f"✅ *{res['mijoz']}* — to'lov qabul qilindi\n\n"
                f"💵 {som(res['summa'])} so'm{izoh}\n{holat}")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"delt:{res['tolov_id']}")]])
        return text, kb
    # qaytarish
    if res.get("aggregate"):
        qq = res["qolgan_qarz"]
        holat = f"💰 Qolgan qarz: {som(qq)} so'm" if qq >= 0 else f"💰 {som(-qq)} so'm — haqi bor"
        kam = "\n(shuncha ochiq edi, shuncha yozildi)" if res.get("kam") else ""
        satrlar = "\n".join(f"  {x['partiya_raqam']}-partiya: {son(x['qty'])} ta" for x in res["taqsim"])
        text = (f"✅ *{res['mijoz']}* — {son(res['qty'])} ta {res['mahsulot']} qaytdi{kam}\n"
                f"{satrlar}\n{holat}")
        ids = ",".join(str(i) for i in res["return_ids"])
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"delr:{ids}")]]) if len(ids) <= 55 else None
        return text, kb
    ortdi = "\n(qolgani shuncha edi, shuncha yozildi)" if res.get("ortdi") else ""
    qq = res["qolgan_qarz"]
    holat = f"💰 Qolgan qarz: {som(qq)} so'm" if qq >= 0 else f"💰 {som(-qq)} so'm — haqi bor"
    text = (f"✅ *{res['mijoz']}* — {res['partiya_raqam']}-partiya\n\n"
            f"📥 {son(res['qty'])} ta {res['mahsulot']} qaytdi{ortdi}\n"
            f"📦 Qolgan: {son(res['qolgan'])} ta\n"
            f"🧮 Shu partiya: {som(res['partiya_narx'])} so'm\n{holat}")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"delr:{res['return_id']}")]])
    return text, kb


def _pending_dict(t):
    return {"amal": t.amal.value if hasattr(t.amal, "value") else t.amal,
            "mijoz": t.mijoz, "telefon": getattr(t, "telefon", None),
            "mahsulot": t.mahsulot, "miqdor": t.miqdor, "kunlik_narx": t.kunlik_narx,
            "partiya": t.partiya, "hammasi": t.hammasi, "sana": t.sana,
            "summa": getattr(t, "summa", None), "kun": getattr(t, "kun", None),
            "izoh": getattr(t, "izoh", None),
            "tushunildi": True, "transkript": getattr(t, "transkript", "") or ""}


class _T:
    def __init__(self, d):
        self.__dict__.update(d)


def _disamb_kb(matches, allow_new=False, ism=None):
    rows = [[InlineKeyboardButton(f"{m['ism']} · {m['telefon'] or 'raqamsiz'}", callback_data=f"pick:{m['id']}")]
            for m in matches]
    if allow_new and ism:
        rows.append([InlineKeyboardButton(f"➕ Yangi mijoz: {ism}", callback_data="picknew")])
    return InlineKeyboardMarkup(rows)


async def _send_excel(message, detail):
    try:
        bio = excel.mijoz_excel(detail)
        nom = "".join(c for c in detail["mijoz"] if c.isalnum() or c in " _-").strip() or "mijoz"
        if detail.get("kesim_sana"):
            nom += "_" + detail["kesim_sana"]
        await message.reply_document(document=InputFile(bio, filename=f"{nom}.xlsx"))
    except Exception:
        log.exception("excel yuborishda xatolik")


async def _finish(update: Update, mijoz_id, t):
    res = logic.apply(mijoz_id, t)
    text, kb = fmt(res)
    await update.effective_message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    if res.get("ok") and res.get("amal") == "malumot":
        await _send_excel(update.effective_message, res["detail"])


def _arrow_dir(s):
    s = s or ""
    if "⬆" in s or "🔼" in s or "☝" in s:
        return "chiqish"
    if "⬇" in s or "🔽" in s or "👇" in s:
        return "qaytarish"
    return None


def _only_arrows(s):
    return _arrow_dir(s) is not None and re.sub(r"[⬆⬇🔼🔽☝👇\uFE0F\s]", "", s or "") == ""


# ---------- Amalni yo'naltirish ----------
async def bajar(update: Update, ctx: ContextTypes.DEFAULT_TYPE, t):
    # ⬆️/⬇️ stiker orqali yo'nalish tanlangan bo'lsa — o'shani qo'llaymiz
    yon = ctx.user_data.pop("yonalish", None)
    if yon:
        try:
            t.amal = ai.Amal(yon)
            t.tushunildi = True
        except Exception:
            pass

    if not t.tushunildi or not t.amal or not t.mijoz:
        await update.effective_message.reply_text(f"Tushunolmadim 🤔 Qaytaring.\nEshitganim: «{t.transkript}»")
        return

    amal = t.amal.value if hasattr(t.amal, "value") else t.amal
    tel = db.clean_phone(getattr(t, "telefon", None))
    matches = db.mijozlar_by_name(t.mijoz)
    if tel:
        byphone = [m for m in matches if tel in db.phone_list(m["telefon"])]
        if byphone:
            matches = byphone

    # 1) Aniq mos kelish
    if len(matches) == 1:
        await _finish(update, matches[0]["id"], t)
        return
    if len(matches) > 1:
        ctx.user_data["pending"] = _pending_dict(t)
        await update.effective_message.reply_text(
            f"«{t.mijoz}» ismli bir nechta mijoz bor. Qaysi biri? 👇",
            reply_markup=_disamb_kb(matches),
        )
        return

    # 2) Telefon bilan yangi mijoz (chiqish)
    if tel and amal == "chiqish":
        await _finish(update, db.add_mijoz(t.mijoz, tel), t)
        return

    # 3) Imloviy o'xshash mijoz bormi? (Fathulla ~ Fatxulla)
    fuzzy = db.similar_mijozlar(t.mijoz)
    if fuzzy:
        ctx.user_data["pending"] = _pending_dict(t)
        await update.effective_message.reply_text(
            f"«{t.mijoz}» topilmadi, lekin o'xshash mijoz bor. O'shami yoki yangimi? 👇",
            reply_markup=_disamb_kb(fuzzy, allow_new=(amal == "chiqish"), ism=t.mijoz),
        )
        return

    # 4) O'xshashi ham yo'q
    if amal == "chiqish":
        await _finish(update, db.add_mijoz(t.mijoz, tel), t)
        return
    await update.effective_message.reply_text(f"«{t.mijoz}» topilmadi.")


# ---------- Komandalar ----------
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    uid = update.effective_user.id
    url = webapp_url()
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📊 Hisobni ochish", web_app=WebAppInfo(url=url))]]) if url else None
    admin_qatri = "\n/xodimlar — xodimlar · /limit — yig'ish chegarasi" if db.is_admin(uid) else ""
    await update.message.reply_text(
        "Salom! Men ijara hisobi botiman. 🏗\n\n"
        "*Ovoz* yoki *matn* yuboring:\n\n"
        "📤 «Abbosga 100 ta lesa chiqdi, kuniga 2000 so'm»\n"
        "📥 «Abbos 1-partiyadan 30 ta qaytardi»\n\n"
        "Bir xil ismli mijoz bo'lsa — «qaysi biri?» deb so'rayman.\n\n"
        "/mijozlar — barcha qarzlar\n/qarzdorlar — pul yig'ish ro'yxati (Excel)\n"
        "/hisobot — umumiy Excel hisobot\n"
        "/kunlik — bugungi hisobot\n/xarajat — AI sarfi\n/app — hisobni ochish"
        f"{admin_qatri}\n\n"
        f"🆔 Sizning ID: `{uid}`",
        parse_mode="Markdown", reply_markup=kb,
    )


async def mijozlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    ml = db.mijozlar()
    if not ml:
        await update.message.reply_text("Hozircha mijoz yo'q.")
        return
    lines = ["🏗 *Mijozlar qarzi:*\n"]
    for m in ml:
        tel = f" · {m['telefon']}" if m["telefon"] else ""
        lines.append(f"👤 *{m['mijoz']}*{tel}\n   {som(m['qolgan_qarz'])} so'm ({son(m['jami_qolgan'])} dona)")
    lines.append(f"\n💰 *Umumiy qarz:* {som(sum(m['qolgan_qarz'] for m in ml))} so'm")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def app_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    url = webapp_url()
    if not url:
        await update.message.reply_text("Mini App manzili yo'q. Railway'da domen (Networking → Generate Domain) qo'shing.")
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📊 Hisobni ochish", web_app=WebAppInfo(url=url))]])
    base = url.split("?")[0]
    await update.message.reply_text(
        "Ijara hisobini ochish 👇\n\n"
        f"🌐 Brauzer / ilova uchun havola:\n`{base}`\n\n_Batafsil:_ /ilova",
        parse_mode="Markdown", reply_markup=kb, disable_web_page_preview=True)


async def ilova_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    url = webapp_url()
    if not url:
        await update.message.reply_text("Domen yo'q. Railway'da Networking → Generate Domain qiling.")
        return
    base = url.split("?")[0]
    await update.message.reply_text(
        "🔨 *TEMIRCHI — ilova*\n\n"
        "Telegramsiz, alohida dastur bo'lib ishlaydi. Havola:\n\n"
        f"`{base}`\n\n"
        "👆 _bosib nusxa oling_\n\n"
        "📱 *Telefonda:*\n"
        "1. Havolani *Chrome*da oching (Telegram ichida emas)\n"
        "2. Login va parolni kiriting\n"
        "3. Menyu ⋮ → «Ilovani o'rnatish» / «Ekranga qo'shish»\n\n"
        "💻 *Kompyuterda:*\n"
        "1. Chrome yoki Edge'da havolani oching\n"
        "2. Login va parolni kiriting\n"
        "3. Manzil qatorining o'ng chetidagi ⊕ «O'rnatish»ni bosing\n\n"
        "🔑 Login/parol: adminda (`/parol` buyrug'i)",
        parse_mode="Markdown", disable_web_page_preview=True)


async def kunlik_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    k = db.kunlik()
    sana = k["sana"].split("-")
    sana = f"{sana[2]}.{sana[1]}.{sana[0][2:]}" if len(sana) == 3 else k["sana"]
    lines = [f"📅 *Bugungi hisobot* ({sana})\n"]
    if k["chiqish"]:
        lines.append("📤 *Chiqqan:*")
        for c in k["chiqish"]:
            lines.append(f"• {c['mijoz']}: {son(c['miqdor'])} ta {c['mahsulot']} · kuniga {som(c['kunlik_narx'])} so'm")
    if k["qaytish"]:
        lines.append("\n📥 *Qaytgan:*")
        for c in k["qaytish"]:
            lines.append(f"• {c['mijoz']}: {son(c['miqdor'])} ta {c['mahsulot']}")
    if not k["chiqish"] and not k["qaytish"]:
        lines.append("Bugun harakat bo'lmadi.")
    else:
        tc = sum(c["miqdor"] for c in k["chiqish"])
        tq = sum(c["miqdor"] for c in k["qaytish"])
        lines.append(f"\n📊 Jami: chiqqan {son(tc)} dona · qaytgan {son(tq)} dona")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def xarajat_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    s = db.oylik_sarf()
    in_price = float(os.getenv("GEMINI_IN_USD", "0.30"))
    out_price = float(os.getenv("GEMINI_OUT_USD", "2.50"))
    kurs = float(os.getenv("USD_UZS", "12650"))
    usd = s["in_tok"] / 1_000_000 * in_price + s["out_tok"] / 1_000_000 * out_price
    somm = usd * kurs
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    lines = [
        f"📊 *Gemini (AI) sarfi* — {s['oy']}\n",
        f"So'rovlar: {s['req']} ta",
        f"Kirish tokenlar: {som(s['in_tok'])}",
        f"Chiqish tokenlar: {som(s['out_tok'])}",
        f"\n💵 Taxminiy narx: *${usd:.2f}* (~{som(somm)} so'm)",
        f"Model: {model}",
        "\nℹ️ Google AI Studio *bepul* rejimida bo'lsangiz — narx 0 (limit bor). "
        "Aniq to'lov: AI Studio / Cloud Billing dashboardida.\n"
        "🖥 Server (Railway) haqi alohida — Railway dashboardida.",
    ]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------- Qarzdorlar / chegara ----------
async def hisobot_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    try:
        await update.message.reply_text("⏳ Hisobot tayyorlanmoqda…")
    except Exception:
        pass
    try:
        ml = db.mijozlar()
    except Exception as e:
        log.exception("hisobot mijozlar xato")
        await update.message.reply_text(f"⚠️ Hisobot xatosi: {type(e).__name__}: {str(e)[:200]}")
        return
    if not ml:
        # Diagnostika: baza bo'shmi yoki boshqa joygami?
        import os as _os
        try:
            import sqlite3 as _s
            _c = _s.connect(str(db.DB_PATH))
            _n = _c.execute("SELECT COUNT(*) FROM mijozlar").fetchone()[0]
            _c.close()
        except Exception as e:
            _n = f"?({type(e).__name__})"
        _sz = (_os.path.getsize(db.DB_PATH) if _os.path.exists(db.DB_PATH) else "fayl yo'q")
        await update.message.reply_text(
            "Hozircha mijoz yo'q.\n\n🔧 DIAGNOSTIKA (buni Claude'ga yuboring):\n"
            f"Bazadagi mijozlar: {_n}\n"
            f"DB fayl: {db.DB_PATH}\n"
            f"DATA_DIR: {db.DATA_DIR}\n"
            f"Fayl hajmi: {_sz}")
        return
    jami_qarz = sum((m.get("qolgan_qarz") or 0) for m in ml)
    # Tovar ustunlari — BITTA so'rovda (har mijoz uchun alohida emas): yengil va ishonchli
    _seen = set()
    try:
        _omap_all = db.hammasi_ostatka_map("ijara")
    except Exception:
        log.exception("ostatka map xato")
        _omap_all = {}
    for m in ml:
        omap = _omap_all.get(m.get("id"), {})
        m["ostatka_map"] = omap
        _seen.update(omap.keys())
    try:
        mahsulotlar = [nom for nom in db.ombor_names("ijara") if nom in _seen]
    except Exception:
        mahsulotlar = []
    for nom in _seen:
        if nom not in mahsulotlar:
            mahsulotlar.append(nom)
    try:
        brovdan = db.umumiy_brovdan("ijara")
    except Exception:
        brovdan = None
    try:
        bio = excel.umumiy_excel(ml, sana=db.today_tk().isoformat(),
                                 mahsulotlar=mahsulotlar, brovdan=brovdan)
        await update.message.reply_document(
            document=InputFile(bio, filename="umumiy_hisobot.xlsx"),
            caption=f"📊 Umumiy hisobot · {len(ml)} ta mijoz · umumiy qarz {som(jami_qarz)} so'm")
    except Exception:
        log.exception("umumiy excel xatolik")
        # Matnli zaxira — Excel chiqmasa ham hisobot baribir keladi
        try:
            top = sorted(ml, key=lambda m: (m.get("qolgan_qarz") or 0), reverse=True)
            lines = [f"📊 *Umumiy hisobot* · {len(ml)} ta mijoz",
                     f"Umumiy qarz: {som(jami_qarz)} so'm", ""]
            for m in top[:40]:
                lines.append(f"• {m.get('mijoz','')} — {som(m.get('qolgan_qarz') or 0)} so'm")
            if len(ml) > 40:
                lines.append(f"…yana {len(ml) - 40} ta mijoz")
            await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        except Exception:
            log.exception("matnli hisobot ham xato")
            await update.message.reply_text(f"📊 {len(ml)} ta mijoz · umumiy qarz {som(jami_qarz)} so'm")


async def qarzdorlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    lst = db.qarzdorlar()
    if not lst:
        await update.message.reply_text("Qarzdor yo'q. 👍")
        return
    limit_kun = db.get_limit_kun()
    over = [x for x in lst if x["over"]]
    lines = [f"📋 *Qarzdorlar* ({len(lst)} ta) · chegara {limit_kun} kunlik ijara\n"]
    for x in lst:
        bel = "🔴" if x["over"] else "🟡"
        kun = "rental yo'q" if x["kun"] is None else f"{round(x['kun'])} kunlik"
        tel = f" · {x['telefon']}" if x["telefon"] else ""
        lines.append(f"{bel} *{x['ism']}*{tel}\n   {som(x['qarz'])} so'm · {kun}")
    lines.append(f"\n🔴 Yig'ish kerak: {len(over)} ta · 🟡 Kuzatuvda: {len(lst) - len(over)} ta")
    lines.append(f"💰 Umumiy qarz: {som(sum(x['qarz'] for x in lst))} so'm")
    # Chegaradan oshganlarga SMS tugmasi
    kb = None
    if over:
        rows = [[InlineKeyboardButton(f"📩 SMS: {x['ism']}", callback_data=f"sms:{x['id']}")]
                for x in over[:20] if x["telefon"]]
        if rows:
            kb = InlineKeyboardMarkup(rows)
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=kb)
    try:
        bio = excel.qarzdorlar_excel(lst, limit_kun, sana=db.today_tk().isoformat())
        await update.message.reply_document(document=InputFile(bio, filename="qarzdorlar.xlsx"))
    except Exception:
        log.exception("qarzdorlar excel xatolik")


async def sardor_ulash_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Xodim: kompyuterni Sardor ishchisi qilib ulash. Ulanish so'rovi shu odamga keladi (15 daqiqa)."""
    if not await guard(update):
        return
    uid = update.effective_user.id
    if db.faqat_korish(uid):
        await update.message.reply_text("Sizda bu amal uchun ruxsat yo'q.")
        return
    db.set_sozlama("sardor_tasdiqchi", f"{uid}|{db.now_tk().isoformat()}")
    url = (webapp_url() or "(manzil topilmadi)").split("?")[0]
    await update.message.reply_text(
        "📞 Sardor ishchisini ulash\n\nKompyuterdagi bot_url.txt ichiga:\n" + url +
        "\n\nKeyin A_SARDOR_ISHCHI.bat ni ishga tushiring — 15 daqiqa ichida shu yerga ✅ ruxsat tugmasi keladi.")


async def sardor_juft_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    _t = (db.get_sozlama("sardor_tasdiqchi") or "").split("|")[0]
    if not (db.is_owner(q.from_user.id) or db.is_admin(q.from_user.id) or _t == str(q.from_user.id)):
        await q.answer("Sizda ruxsat yo'q", show_alert=True)
        return
    amal, kod = q.data.split(":", 1)
    if amal == "sardorok":
        v = db.sardor_juft_tasdiq(kod)
        await q.answer("Ruxsat berildi" if v else "Kod eskirgan")
        await q.edit_message_text(f"✅ Kompyuter ulandi ({v['nom']}). Endi mijoz kartasidagi 🟢🟡🔴 tugmalar ishlaydi." if v else "Kod eskirgan.")
    else:
        await q.answer("Rad etildi")
        await q.edit_message_text("❌ Rad etildi.")


async def sardor_kalit_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Faqat ega: ofis kompyuteridagi Sardor ishchisi uchun manzil va kalit."""
    if not db.is_owner(update.effective_user.id):
        return
    url = (webapp_url() or "(WEBAPP_URL topilmadi)").split("?")[0]
    await update.message.reply_text(
        "📞 Sardor ishchisi sozlamasi (kompyuterdagi AI_Operator papkasiga):\n\n"
        f"bot_url.txt ichiga:\n{url}\n\nsardor_kalit.txt ichiga:\n{db.sardor_kalit()}\n\n"
        "⚠️ Kalitni hech kimga bermang.")


async def sms_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if not ctx.args or not ctx.args[0].lstrip("-").isdigit():
        await update.message.reply_text("Format: `/sms <mijoz_id>`\n(mijoz ID sini /qarzdorlar dagi tugmadan olish osonroq)", parse_mode="Markdown")
        return
    await _sms_sorov(update.effective_message, int(ctx.args[0]))


async def _sms_sorov(message, mid):
    d = db.mijoz_detail(mid)
    if not d:
        await message.reply_text("Mijoz topilmadi.")
        return
    if not sms.is_configured():
        await message.reply_text("📵 SMS hali sozlanmagan. Railway'da ESKIZ_EMAIL, ESKIZ_PASSWORD, ESKIZ_FROM ni qo'shing.")
        return
    tel = sms.normalize_phone(d.get("telefon"))
    if not tel:
        await message.reply_text(f"«{d['mijoz']}» da to'g'ri telefon raqami yo'q.")
        return
    matn = sms.build_message(d)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Ha, yubor", callback_data=f"smsok:{mid}"),
        InlineKeyboardButton("❌ Yo'q", callback_data="smsno"),
    ]])
    await message.reply_text(
        f"📩 *{d['mijoz']}* ({tel}) ga yuboriladi:\n\n«{matn}»\n\nYuborilsinmi?",
        parse_mode="Markdown", reply_markup=kb)


async def shablon_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    if not sms.is_configured():
        await update.message.reply_text("📵 SMS sozlanmagan (ESKIZ kalitlari yo'q).")
        return
    txt = sms.sample_template()
    await update.message.reply_text(f"📝 Shablon Eskiz moderatsiyasiga yuborilmoqda:\n\n«{txt}»")
    ok, info = await sms.submit_template(txt)
    if ok:
        await update.message.reply_text("✅ Shablon yuborildi. Endi Eskiz moderatsiyasini kuting (bir necha soat). Holatni /shablonlar bilan tekshiring.")
    else:
        await update.message.reply_text(
            f"❌ Yuborilmadi: {info}\n\n"
            "Agar shartnoma/kontrakt haqida bo'lsa — avval Eskizda shartnomani to'liq faollashtiring "
            "(korxona hisobidan 300 000 balans), keyin qayta yuboring.")


async def shablonlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    if not sms.is_configured():
        await update.message.reply_text("📵 SMS sozlanmagan.")
        return
    ok, data = await sms.list_templates()
    if not ok:
        await update.message.reply_text(f"❌ Olinmadi: {data}")
        return
    items = data if isinstance(data, list) else []
    if not items:
        await update.message.reply_text("Hozircha shablon yo'q. /shablon bilan yuboring.")
        return
    lines = ["📝 *Shablonlar holati:*\n"]
    for it in items:
        if not isinstance(it, dict):
            continue
        txt = str(it.get("template") or it.get("text") or "")[:55]
        st = str(it.get("status") or it.get("moderation") or it.get("original_status") or "—")
        lines.append(f"• «{txt}…»\n  holat: *{st}*")
    lines.append("\n_«active/tasdiqlangan» → tayyor · «moderation/на модерации» → kutilyapti_")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def yiguvchi_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    if ctx.args:
        a = ctx.args[0]
        if a.lower() in ("off", "yoq", "ochir", "o'chir", "0"):
            db.set_sozlama("yiguvchi_id", "")
            await update.message.reply_text("✅ Pul yig'uvchi o'chirildi. Kunlik hisobot barcha xodimlarga boradi.")
            return
        if a.lstrip("-").isdigit():
            db.set_sozlama("yiguvchi_id", a)
            await update.message.reply_text(
                f"✅ Pul yig'uvchi belgilandi: `{a}`\n\n"
                f"Har kuni {YIGISH_SOAT}:00 da shu odamga boradi:\n"
                "📋 Barcha qarzdorlar (Excel bilan)\n"
                "🔴 Chegaradan oshganlar — alohida (Excel bilan)\n\n"
                "⚠️ Bu odam botni bir marta ochsin (/start bossin) — shunda bot unga xabar yubora oladi.",
                parse_mode="Markdown")
            return
    cur = db.get_sozlama("yiguvchi_id")
    txt = f"🧾 Pul yig'uvchi: `{cur}`" if cur else "🧾 Pul yig'uvchi belgilanmagan (hisobot barcha xodimlarga boradi)."
    await update.message.reply_text(
        txt + "\n\nBelgilash: `/yiguvchi <id>` · O'chirish: `/yiguvchi off`", parse_mode="Markdown")


async def brovdan_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    gr = db.brov_list()
    if not gr:
        await update.message.reply_text("Brovdan olingan narsa yo'q. 👍")
        return
    lines = ["🔁 *Brovdan olinganlar*\n"]
    jami = 0.0
    for g in gr:
        if g["qolgan"] <= 0:
            continue
        jami += g["qolgan"]
        lines.append(f"👤 *{g['kim']}* — {son(g['qolgan'])} ta qaytarilmagan")
        for b in g["items"]:
            if b["qolgan"] > 0:
                lines.append(f"   • {b['mahsulot']}: {son(b['qolgan'])}/{son(b['miqdor'])} · {str(b['sana'])[:10]}")
    if jami <= 0:
        await update.message.reply_text("Hammasi qaytarilgan. ✅")
        return
    lines.append(f"\n📦 Jami qaytarilmagan: *{son(jami)} ta*")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
    try:
        bio = excel.brov_excel(gr, sana=db.today_tk().isoformat())
        await update.message.reply_document(document=InputFile(bio, filename="brovdan.xlsx"))
    except Exception:
        log.exception("brov excel xatolik")


async def nomlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    lst = db.partiya_nomlari()
    if not lst:
        await update.message.reply_text("Partiya yo'q.")
        return
    yaxshi = [x for x in lst if x["omborda_bor"]]
    yomon = [x for x in lst if not x["omborda_bor"]]
    lines = ["🔤 *Partiyalardagi tovar nomlari*\n"]
    if yomon:
        lines.append("❌ *Omborda topilmadi* (to'g'rilash kerak):")
        for x in yomon[:25]:
            lines.append(f"   • {x['nom']} — {x['soni']} ta partiya")
        lines.append("")
    if yaxshi:
        lines.append("✅ *Ombor bilan mos:*")
        for x in yaxshi[:25]:
            lines.append(f"   • {x['nom']} — {x['soni']} ta")
    lines.append("\n*To'g'rilash:* `/nom Fasadni lesa = lesa`\n*Keyin:* `/ombor_hisobla`")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def nom_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    txt = " ".join(ctx.args or "")
    if "=" not in txt:
        await update.message.reply_text(
            "Format: `/nom eski nom = yangi nom`\n"
            "Masalan: `/nom Fasadni lesa = lesa`\n\n"
            "Barcha partiyalarda o'sha nom almashadi. Ro'yxat: /nomlar", parse_mode="Markdown")
        return
    eski, yangi = txt.split("=", 1)
    res = db.rename_mahsulot(eski.strip(), yangi.strip())
    if not res.get("ok"):
        await update.message.reply_text(f"❌ {res.get('xato')}")
        return
    await update.message.reply_text(
        f"✅ «{eski.strip()}» → «{yangi.strip()}»\n"
        f"{res['partiya']} ta partiyada o'zgartirildi.\n\n"
        "Endi `/ombor_hisobla` bilan omborni qayta sanang.", parse_mode="Markdown")


async def ombor_hisobla_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    await update.message.reply_text("⏳ Hisoblanyapti…")
    res = db.ombor_recalc()
    oz = res["ozgargan"]
    nomos = res["nomos"]
    lines = ["🔄 *Ombor qayta hisoblandi*\n"]
    if oz:
        lines.append("*O'zgarganlar (arendada):*")
        for x in oz[:30]:
            lines.append(f"   • {x['name']}: {som(x['eski'])} → *{som(x['yangi'])}* (omborda {som(x['omborda'])})")
    else:
        lines.append("Hammasi joyida edi, o'zgarish yo'q. ✅")
    if nomos:
        lines.append("\n⚠️ *Ombordan topilmadi* (arendada turibdi, lekin bunday tovar yo'q):")
        for nom, q in nomos[:20]:
            lines.append(f"   • {nom} — {som(q)} dona")
        lines.append("_Ularni `/nom eski = yangi` bilan to'g'rilang yoki omborga qo'shing._")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def parol_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    a = ctx.args or []
    # Umumiy (hamma uchun bitta) login
    if a and a[0].lower() in ("umumiy", "bitta", "hammaga_bitta"):
        if len(a) < 3:
            u = db.get_xodim(db.UMUMIY_ID)
            hozir = f"\n\nHozirgi: login `{u['login']}` · rol {u['rol']}" if (u and u.get("login")) else "\n\n_Hali qo'yilmagan._"
            await update.message.reply_text(
                "🔑 *Umumiy login (hamma uchun bitta)*\n\n"
                "Qo'yish: `/parol umumiy <login> <parol>`\n"
                "Masalan: `/parol umumiy temirchi 2026`\n\n"
                "Admin huquqi bilan: `/parol umumiy temirchi 2026 admin`\n"
                "O'chirish: `/parol umumiy ochir`" + hozir, parse_mode="Markdown")
            return
        if a[1].lower() == "ochir":
            db.umumiy_ochir()
            await update.message.reply_text("🗑 Umumiy login o'chirildi.")
            return
        login, parol = a[1], a[2]
        rol = a[3] if len(a) > 3 else "xodim"
        res = db.set_umumiy_parol(login, parol, rol)
        if not res.get("ok"):
            await update.message.reply_text(f"❌ {res.get('xato')}")
            return
        url = webapp_url() or ""
        base = url.split("?")[0]
        await update.message.reply_text(
            f"✅ *Umumiy login tayyor*\n\n"
            f"🔑 Login: `{res['login']}`\n🔒 Parol: `{parol}`\n👤 Huquq: {res['rol']}\n\n"
            f"🌐 Havola:\n`{base}`\n\n"
            "_Hamma xodim shu login/parol bilan kiradi._\n"
            "Alohida loginlarni o'chirish: `/parol ochir hamma`",
            parse_mode="Markdown", disable_web_page_preview=True)
        return
    # Perech (buxgalter — faqat perechisleniya mijozlar)
    if a and a[0].lower() in ("perech", "buxgalter", "perechisleniya"):
        if len(a) < 3:
            p = db.get_xodim(db.PERECH_ID)
            hozir = f"\n\nHozirgi: login `{p['login']}`" if (p and p.get("login")) else "\n\n_Hali qo'yilmagan._"
            await update.message.reply_text(
                "🏦 *Perech login (faqat perechisleniya mijozlar)*\n\n"
                "Kirgan odam FAQAT perechisleniya mijozlarni ko'radi (o'zgartira olmaydi).\n\n"
                "Qo'yish: `/parol perech <login> <parol>`\n"
                "Masalan: `/parol perech buxgalter 2026`\n"
                "O'chirish: `/parol perech ochir`" + hozir, parse_mode="Markdown")
            return
        if a[1].lower() == "ochir":
            db.perech_ochir()
            await update.message.reply_text("🗑 Perech login o'chirildi.")
            return
        login, parol = a[1], a[2]
        res = db.set_perech_parol(login, parol)
        if not res.get("ok"):
            await update.message.reply_text(f"❌ {res.get('xato')}")
            return
        url = webapp_url() or ""
        base = url.split("?")[0]
        await update.message.reply_text(
            f"✅ *Perech login tayyor (buxgalter)*\n\n"
            f"🔑 Login: `{res['login']}`\n🔒 Parol: `{parol}`\n\n"
            f"🌐 Havola:\n`{base}`\n\n"
            "_Shu login bilan kirgan FAQAT perechisleniya mijozlarni ko'radi._",
            parse_mode="Markdown", disable_web_page_preview=True)
        return
    # Lyulka (faqat lyulka mijozlari — faqat qaytarish, pul yo'q)
    if a and a[0].lower() in ("lyulka", "lulka", "lyulkachi"):
        if len(a) < 3:
            p = db.get_xodim(db.LYULKA_ID)
            hozir = f"\n\nHozirgi: login `{p['login']}`" if (p and p.get("login")) else "\n\n_Hali qo'yilmagan._"
            await update.message.reply_text(
                "🛗 *Lyulka login (faqat lyulka mijozlari)*\n\n"
                "Kirgan odam FAQAT lyulka olgan mijozlarni ko'radi. "
                "Pul ko'rinmaydi — faqat qaytganini belgilaydi.\n\n"
                "Qo'yish: `/parol lyulka <login> <parol>`\n"
                "Masalan: `/parol lyulka lyulka 2026`\n"
                "O'chirish: `/parol lyulka ochir`" + hozir, parse_mode="Markdown")
            return
        if a[1].lower() == "ochir":
            db.lyulka_ochir()
            await update.message.reply_text("🗑 Lyulka login o'chirildi.")
            return
        login, parol = a[1], a[2]
        res = db.set_lyulka_parol(login, parol)
        if not res.get("ok"):
            await update.message.reply_text(f"❌ {res.get('xato')}")
            return
        url = webapp_url() or ""
        base = url.split("?")[0]
        await update.message.reply_text(
            f"✅ *Lyulka login tayyor*\n\n"
            f"🔑 Login: `{res['login']}`\n🔒 Parol: `{parol}`\n\n"
            f"🌐 Havola:\n`{base}`\n\n"
            "_Shu login bilan kirgan FAQAT lyulka mijozlarni ko'radi, "
            "pul ko'rmaydi, faqat qaytganini belgilaydi._",
            parse_mode="Markdown", disable_web_page_preview=True)
        return
    if len(a) == 2 and a[0].lower() == "ochir" and a[1].lower() in ("hamma", "hammasi", "all"):
        db.barcha_parollarni_ochir()
        await update.message.reply_text("🗑 Alohida loginlar o'chirildi (umumiy login qoldi).")
        return
    if len(a) == 1 and a[0].lower() in ("hammaga", "hamma", "all"):
        import random
        yaratildi, bor = [], []
        for x in db.all_xodimlar():
            if x["id"] in (db.UMUMIY_ID, db.PERECH_ID):
                continue  # maxsus hisoblar (umumiy/perech) — bu yerda emas
            if x.get("login"):
                bor.append(x)
                continue
            asos = "".join(ch for ch in (x.get("ism") or "").lower()
                           if ch.isalnum()) or f"id{x['id']}"
            login, n = asos, 1
            while any((y.get("login") or "") == login for y in db.all_xodimlar()):
                n += 1
                login = f"{asos}{n}"
            parol = str(random.randint(1000, 9999))
            r = db.set_parol(x["id"], login, parol)
            if r.get("ok"):
                yaratildi.append((x, login, parol))
        if not yaratildi:
            await update.message.reply_text("Hammasida login bor. Ro'yxat: `/parol royxat`", parse_mode="Markdown")
            return
        lines = ["🔑 *Login va parollar yaratildi*\n"]
        for x, login, parol in yaratildi:
            rol = "👑" if x["rol"] == "admin" else "👷"
            lines.append(f"{rol} *{x.get('ism') or x['id']}*\n   login: `{login}` · parol: `{parol}`")
        if bor:
            lines.append(f"\n_({len(bor)} tasida allaqachon bor edi)_")
        lines.append("\n📋 Har biriga o'z login/parolini yuboring.")
        lines.append("🔗 Havola: /ilova")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return
    if len(a) == 1 and a[0].lower() in ("royxat", "list", "kim"):
        lst = db.loginli_xodimlar()
        if not lst:
            await update.message.reply_text("Hali hech kimga login berilmagan.")
            return
        lines = ["🔑 *Ilovaga kira oladiganlar:*\n"]
        for x in lst:
            rol = "👑" if x["rol"] == "admin" else "👷"
            lines.append(f"{rol} *{x.get('ism') or x['id']}* — login: `{x['login']}`")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return
    if len(a) == 2 and a[0].lower() == "ochir" and a[1].lstrip("-").isdigit():
        db.parolni_ochir(int(a[1]))
        await update.message.reply_text("🗑 Login/parol o'chirildi.")
        return
    if len(a) < 3 or not a[0].lstrip("-").isdigit():
        await update.message.reply_text(
            "🔑 *Ilova uchun login/parol*\n\n"
            "Berish: `/parol <id> <login> <parol>`\n"
            "Masalan: `/parol 12345678 akmal 4477`\n\n"
            "Umumiy (bitta) login: `/parol umumiy <login> <parol>`\n"
            "Lyulka (faqat lyulka, pulsiz): `/parol lyulka <login> <parol>`\n"
            "Hammaga alohida: `/parol hammaga`\n"
            "Ro'yxat: `/parol royxat`\n"
            "O'chirish: `/parol ochir <id>`\n\n"
            "_Xodim avval /xodim_qosh bilan qo'shilgan bo'lsin._", parse_mode="Markdown")
        return
    uid, login, parol = int(a[0]), a[1], " ".join(a[2:])
    res = db.set_parol(uid, login, parol)
    if not res.get("ok"):
        await update.message.reply_text(f"❌ {res.get('xato')}")
        return
    url = webapp_url() or "(domen yo'q)"
    base = url.split("?")[0]
    await update.message.reply_text(
        f"✅ Login berildi\n\n👤 ID: `{uid}`\n🔑 Login: `{login}`\n🔒 Parol: `{parol}`\n\n"
        f"🌐 Ilova manzili:\n{base}\n\n"
        "_Telefonda brauzerda oching → menyudan «Ekranga qo'shish». "
        "Kompyuterda Chrome → manzil yonidagi «O'rnatish» tugmasi._", parse_mode="Markdown")


async def haydovchilar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    lst = db.haydovchilar()
    lines = [f"🚚 *Haydovchilar* ({len(lst)} ta)\n"] if lst else ["🚚 Hali haydovchi qo'shilmagan.\n"]
    for h in lst:
        lines.append(f"👤 *{h.get('ism') or h['id']}*"
                     + (f" · 📞 {h['telefon']}" if h.get("telefon") else "")
                     + f"\n   🆔 `{h['id']}`")
    lines.append("\n➕ `/haydovchi_qosh <id> <ism>`\n🗑 `/haydovchi_ochir <id>`\n\n"
                 "_Haydovchi botga /start bossin — shunda zakaz xabari boradi._")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def haydovchi_qosh_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    uid, ism = _parse_id_ism(ctx.args)
    if not uid:
        await update.message.reply_text(
            "Format: `/haydovchi_qosh <id> <ism>`\nMasalan: `/haydovchi_qosh 12345678 Aziz`",
            parse_mode="Markdown")
        return
    db.haydovchi_qosh(uid, ism)
    await update.message.reply_text(
        f"✅ 🚚 Haydovchi qo'shildi: *{ism or uid}*\n🆔 `{uid}`\n\n"
        "_Haydovchi botga /start bossin — shunda yangi zakaz xabari boradi._", parse_mode="Markdown")


async def haydovchi_ochir_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    uid, _ = _parse_id_ism(ctx.args)
    if not uid:
        await update.message.reply_text("Format: `/haydovchi_ochir <id>`", parse_mode="Markdown")
        return
    db.haydovchi_ochir(uid)
    await update.message.reply_text("🗑 Haydovchi o'chirildi.")


async def tovarlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    txt = " ".join(ctx.args or "").strip()
    if txt:
        res = db.set_tovar_royxat(txt)
        await update.message.reply_text(f"✅ Tovarlar ro'yxati yangilandi ({res['soni']} ta).")
        return
    juft = db.tovar_juftlar()
    on = db.get_sozlama("tovar_tekshir") == "1"
    lines = [f"📋 *Tovarlar ro'yxati* ({len(juft)} ta)", f"_tekshiruv: {'yoqilgan ✅' if on else 'oʻchiq ⏸'}_\n"]
    for nom, bir in juft:
        lines.append(f"   • {nom} — _{bir}_")
    lines.append(f"\n📦 1 komplekt = {int(db.KOM_TA)} ta.")
    lines.append("«kom» yozilsa ombordan 1, «ta» yozilsa 0.5 ayriladi (kom tovarlarda).")
    lines.append("\n*O'zgartirish:* `/tovarlar Oyoq 2m kom, Rezba 1m ta` (vergul bilan)")
    lines.append("*Yoqish:* `/tekshir on`")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def tekshir_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    if ctx.args and ctx.args[0].lower() in ("on", "off", "ha", "yoq", "1", "0"):
        on = ctx.args[0].lower() in ("on", "ha", "1")
        db.set_sozlama("tovar_tekshir", "1" if on else "0")
        await update.message.reply_text(
            "✅ Tovar tekshiruvi *YOQILDI* — endi ijarada faqat ombordagi tovar nomlarini qabul qiladi, boshqasiga «to'g'ri yozing» deydi." if on
            else "⏸ Tovar tekshiruvi *o'chirildi* — istalgan nom bilan chiqarish mumkin.", parse_mode="Markdown")
        return
    cur = db.get_sozlama("tovar_tekshir") == "1"
    await update.message.reply_text(
        f"🔎 Tovar tekshiruvi: *{'yoqilgan' if cur else 'oʻchiq'}*\n\n"
        "Yoqilganda ijarada faqat ombordagi tovar nomlari qabul qilinadi. "
        "Avval Mini App'da ombor ro'yxatini to'g'rilab oling, keyin yoqing.\n\n"
        "Yoqish: `/tekshir on` · O'chirish: `/tekshir off`", parse_mode="Markdown")


async def limit_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    if ctx.args and ctx.args[0].lstrip("-").isdigit():
        n = int(ctx.args[0])
        if n < 1:
            await update.message.reply_text("Chegara kamida 1 kun bo'lsin.")
            return
        db.set_limit_kun(n)
        await update.message.reply_text(
            f"✅ Chegara o'zgartirildi: *{n} kunlik ijara*.\n"
            "Qarzi shu chegaradan oshgan mijozlar uchun pul yig'ish eslatmasi keladi.",
            parse_mode="Markdown")
        return
    cur = db.get_limit_kun()
    await update.message.reply_text(
        f"📏 Hozirgi chegara: *{cur} kunlik ijara*.\n\n"
        "Mijozning qarzi shuncha kunlik ijarasiga tenglashsa — «pul yig'ish kerak» deb belgilanadi. "
        "Katta mijozga chegara balandroq, kichigiga past — o'zi miqyosga moslashadi.\n\n"
        "O'zgartirish: `/limit 30`", parse_mode="Markdown")


# ---------- Xodimlarni boshqarish (faqat admin) ----------
def _parse_id_ism(args):
    """'12345 Akmal Aka' -> (12345, 'Akmal Aka'). ID bo'lmasa (None, None)."""
    if not args or not args[0].lstrip("-").isdigit():
        return None, None
    return int(args[0]), (" ".join(args[1:]).strip() or None)


async def xodimlar_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    xs = db.all_xodimlar()
    lines = ["👥 *Xodimlar:*\n"]
    for x in xs:
        rol = "👑 Admin" if x["rol"] == "admin" else "👷 Xodim"
        ega = " · ega" if x["id"] == db.OWNER_ID else ""
        ism = x.get("ism") or "—"
        lines.append(f"{rol}{ega} · {ism}\n   🆔 `{x['id']}`")
    lines.append(
        "\n*Boshqarish:*\n"
        "➕ `/xodim_qosh <id> <ism>`\n"
        "👑 `/admin_qosh <id> <ism>`\n"
        "🗑 `/ochir <id>`"
    )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def xodim_qosh_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    uid, ism = _parse_id_ism(ctx.args)
    if not uid:
        await update.message.reply_text("Format: `/xodim_qosh <id> <ism>`\nMasalan: `/xodim_qosh 12345678 Akmal`", parse_mode="Markdown")
        return
    db.add_xodim(uid, ism, "xodim", update.effective_user.id)
    await update.message.reply_text(f"✅ 👷 Xodim qo'shildi: *{ism or uid}*\n🆔 `{uid}`", parse_mode="Markdown")


async def admin_qosh_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    uid, ism = _parse_id_ism(ctx.args)
    if not uid:
        await update.message.reply_text("Format: `/admin_qosh <id> <ism>`", parse_mode="Markdown")
        return
    db.add_xodim(uid, ism, "admin", update.effective_user.id)
    await update.message.reply_text(f"✅ 👑 Admin qo'shildi: *{ism or uid}*\n🆔 `{uid}`", parse_mode="Markdown")


async def ochir_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    uid, _ = _parse_id_ism(ctx.args)
    if not uid:
        await update.message.reply_text("Format: `/ochir <id>`", parse_mode="Markdown")
        return
    if uid == db.OWNER_ID:
        await update.message.reply_text("Egani o'chirib bo'lmaydi. 🔒")
        return
    target = db.get_xodim(uid)
    if not target:
        await update.message.reply_text("Bunday xodim ro'yxatda yo'q.")
        return
    # Adminni faqat ega o'chira oladi
    if target["rol"] == "admin" and not db.is_owner(update.effective_user.id):
        await update.message.reply_text("Adminni faqat ega (birinchi admin) o'chira oladi.")
        return
    db.remove_xodim(uid)
    holat = "👑 Admin" if target["rol"] == "admin" else "👷 Xodim"
    await update.message.reply_text(f"🗑 {holat} o'chirildi: *{target.get('ism') or uid}*", parse_mode="Markdown")


# ---------- Xabarlar ----------
def _amal_str(a):
    x = getattr(a, "amal", None)
    return x.value if hasattr(x, "value") else x


def _tasdiq_matni(actions):
    lines = ["🎙 *Tushundim — tasdiqlaysizmi?*\n"]
    for a in actions:
        am = _amal_str(a)
        mij = a.mijoz or "?"
        if am == "chiqish":
            lines.append(f"📤 {mij}: {son(a.miqdor or 0)} ta {a.mahsulot or '?'} · kuniga {som(a.kunlik_narx or 0)} so'm")
        elif am == "qaytarish":
            lines.append(f"📥 {mij}: {son(a.miqdor or 0)} ta {a.mahsulot or ''} qaytdi")
        elif am == "tolov":
            lines.append(f"💵 {mij}: to'lov {som(a.summa or 0)} so'm")
        else:
            lines.append(f"• {mij}: {am}")
    return "\n".join(lines)


_TASDIQ_KB = InlineKeyboardMarkup([
    [InlineKeyboardButton("✅ Tasdiqlash", callback_data="tasdiq:ok")],
    [InlineKeyboardButton("✏️ Tahrirlash", callback_data="tasdiq:edit"),
     InlineKeyboardButton("❌ Bekor", callback_data="tasdiq:no")],
])


async def _show_tasdiq(update: Update, ctx: ContextTypes.DEFAULT_TYPE, actions):
    ctx.user_data["tasdiq"] = [_pending_dict(a) for a in actions]
    tr = ""
    for a in actions:
        if getattr(a, "transkript", None):
            tr = a.transkript
            break
    ctx.user_data["tasdiq_transkript"] = tr
    await update.effective_message.reply_text(_tasdiq_matni(actions), parse_mode="Markdown", reply_markup=_TASDIQ_KB)


async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    msg = await update.message.reply_text("🎧 Tinglayapman…")
    try:
        f = await ctx.bot.get_file(update.message.voice.file_id)
        audio = bytes(await f.download_as_bytearray())
        actions = await asyncio.to_thread(ai.from_audio, audio, mime_type="audio/ogg")
        await msg.delete()
    except Exception:
        log.exception("voice xatolik")
        await msg.edit_text("Xatolik yuz berdi. Qaytadan urinib ko'ring.")
        return
    actions = [a for a in actions if a.tushunildi and a.amal]
    if not actions:
        await update.message.reply_text("Tushunolmadim 🤔 Qaytaring.")
        return
    # Mol chiqishi bo'lsa — avval tasdiqlatamiz
    if any(_amal_str(a) == "chiqish" for a in actions):
        await _show_tasdiq(update, ctx, actions)
    else:
        for a in actions:
            await bajar(update, ctx, a)


async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    txt = update.message.text or ""
    if ctx.user_data.get("loc"):
        t = txt.strip()
        # Faqat qisqa, raqamsiz matn = mijoz ismi. Aks holda oddiy buyruq deb ishlaymiz.
        if t and len(t) <= 40 and not any(c.isdigit() for c in t) and len(t.split()) <= 4:
            if await _loc_biriktir(update, ctx, t):
                return
        else:
            ctx.user_data.pop("loc", None)
    if ctx.user_data.pop("await_edit", False):
        try:
            actions = await asyncio.to_thread(ai.from_text, txt)
        except Exception:
            log.exception("tahrir xatolik")
            await update.message.reply_text("Xatolik. Qaytadan urinib ko'ring.")
            return
        actions = [a for a in actions if a.tushunildi and a.amal]
        if not actions:
            await update.message.reply_text("Tushunolmadim 🤔 Qaytaring.")
            return
        return await _show_tasdiq(update, ctx, actions)
    if _only_arrows(txt):
        return await _set_yonalish(update, ctx, _arrow_dir(txt))
    try:
        actions = await asyncio.to_thread(ai.from_text, txt)
    except Exception as e:
        log.exception("text xatolik")
        s = str(e).lower()
        if any(k in s for k in ("503", "unavailable", "high demand", "overloaded",
                                "429", "quota", "resource_exhausted", "rate limit")):
            await update.message.reply_text(
                "🕐 Tizim hozir band. Biroz kutib (10-20 soniya) qaytadan yuboring.")
        else:
            await update.message.reply_text("Xatolik yuz berdi. Qaytadan urinib ko'ring.")
        return
    actions = [a for a in actions if a.tushunildi and a.amal] or actions[:1]
    if not actions:
        await update.message.reply_text("Tushunolmadim 🤔 Qaytaring.")
        return
    for a in actions:
        await bajar(update, ctx, a)


async def _set_yonalish(update: Update, ctx: ContextTypes.DEFAULT_TYPE, yon):
    if yon == "chiqish":
        ctx.user_data["yonalish"] = "chiqish"
        await update.message.reply_text(
            "📤 *Chiqish* rejimi. Endi mijoz va tafsilotlarni yozing/ayting.\n"
            "Masalan: «Abbos 50 ta lesa, kuniga 2000»", parse_mode="Markdown")
    elif yon == "qaytarish":
        ctx.user_data["yonalish"] = "qaytarish"
        await update.message.reply_text(
            "📥 *Qaytarish* rejimi. Endi mijoz va sonini yozing/ayting.\n"
            "Masalan: «Abbos 1-partiyadan 30 ta»", parse_mode="Markdown")
    else:
        await update.message.reply_text("⬆️ (chiqish) yoki ⬇️ (qaytarish) stikerini yuboring.")


async def handle_location(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    loc = update.message.location or (update.message.venue.location if update.message.venue else None)
    if not loc:
        return
    ctx.user_data["loc"] = (loc.latitude, loc.longitude)
    nom = f"\n🏢 {update.message.venue.title}" if update.message.venue else ""
    await update.message.reply_text(
        f"📍 *Lokatsiya qabul qilindi*{nom}\n\n"
        f"`{loc.latitude:.6f}, {loc.longitude:.6f}`\n"
        "👆 _bosib nusxa oling_\n\n"
        "*1-yo'l:* nusxalab, ilovada «🔗 Lokatsiya» maydoniga qo'ying.\n"
        "*2-yo'l:* shu yerga *mijoz ismini* yozing — lokatsiya o'shanga biriktiriladi "
        "va vazifa yaratganda o'zi qo'yiladi.",
        parse_mode="Markdown")


async def _loc_biriktir(update: Update, ctx: ContextTypes.DEFAULT_TYPE, ism):
    """Lokatsiya kutilayotgan bo'lsa — ismga qarab mijozga biriktiradi."""
    loc = ctx.user_data.get("loc")
    if not loc:
        return False
    ms = db.mijozlar_by_name(ism)
    if not ms:
        ms = db.similar_mijozlar(ism)
    if not ms:
        await update.message.reply_text(
            f"«{ism}» topilmadi. Mijoz ismini aniq yozing yoki /start bosing.")
        return True
    if len(ms) > 1:
        ctx.user_data["loc_pending"] = True
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"{m['ism']} · {m['telefon'] or 'raqamsiz'}",
                                                        callback_data=f"loc:{m['id']}")] for m in ms[:8]])
        await update.message.reply_text("Qaysi mijozga biriktiray? 👇", reply_markup=kb)
        return True
    db.set_mijoz_loc(ms[0]["id"], loc[0], loc[1])
    ctx.user_data.pop("loc", None)
    await update.message.reply_text(
        f"✅ Lokatsiya *{ms[0]['ism']}* ga biriktirildi.\n\n"
        "Endi vazifa yaratganingizda haydovchiga avtomat yuboriladi.", parse_mode="Markdown")
    return True


async def handle_sticker(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    emoji = update.message.sticker.emoji if update.message.sticker else ""
    await _set_yonalish(update, ctx, _arrow_dir(emoji))


async def on_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data
    if data.startswith("pick:"):
        mijoz_id = int(data.split(":")[1])
        pending = ctx.user_data.pop("pending", None)
        if not pending:
            await q.edit_message_text("Amal eskirdi. Qaytadan yuboring.")
            return
        res = logic.apply(mijoz_id, _T(pending))
        text, kb = fmt(res)
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)
        if res.get("ok") and res.get("amal") == "malumot":
            await _send_excel(q.message, res["detail"])
    elif data == "picknew":
        pending = ctx.user_data.pop("pending", None)
        if not pending:
            await q.edit_message_text("Amal eskirdi. Qaytadan yuboring.")
            return
        mijoz_id = db.add_mijoz(pending["mijoz"], pending.get("telefon"))
        res = logic.apply(mijoz_id, _T(pending))
        text, kb = fmt(res)
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)
    elif data.startswith("delp:"):
        db.delete_partiya(int(data.split(":")[1]))
        await q.edit_message_text("🗑 Partiya bekor qilindi.")
    elif data.startswith("delr:"):
        for x in data.split(":", 1)[1].split(","):
            if x.strip().isdigit():
                db.delete_return(int(x))
        await q.edit_message_text("🗑 Qaytarish bekor qilindi.")
    elif data.startswith("delt:"):
        db.delete_tolov(int(data.split(":")[1]))
        await q.edit_message_text("🗑 To'lov bekor qilindi.")
    elif data.startswith("dele:"):
        db.delete_eslatma(int(data.split(":")[1]))
        await q.edit_message_text("🗑 Eslatma bekor qilindi.")
    elif data == "tasdiq:ok":
        pending = ctx.user_data.pop("tasdiq", None)
        if not pending:
            await q.edit_message_text("Amal eskirdi. Qaytadan yuboring.")
            return
        await q.edit_message_text("✅ Tasdiqlandi.")
        for pd in pending:
            await bajar(update, ctx, _T(pd))
    elif data == "tasdiq:no":
        ctx.user_data.pop("tasdiq", None)
        await q.edit_message_text("❌ Bekor qilindi.")
    elif data.startswith("loc:"):
        mid = int(data.split(":")[1])
        loc = ctx.user_data.pop("loc", None)
        if not loc:
            await q.edit_message_text("Lokatsiya eskirdi. Qaytadan yuboring.")
            return
        db.set_mijoz_loc(mid, loc[0], loc[1])
        m = db.get_mijoz(mid)
        await q.edit_message_text(f"✅ Lokatsiya *{m['ism'] if m else mid}* ga biriktirildi.",
                                  parse_mode="Markdown")
    elif data.startswith("sms:"):
        await q.edit_message_reply_markup(reply_markup=None)
        await _sms_sorov(q.message, int(data.split(":")[1]))
    elif data == "smsno":
        await q.edit_message_text("❌ SMS bekor qilindi.")
    elif data.startswith("smsok:"):
        mid = int(data.split(":")[1])
        d = db.mijoz_detail(mid)
        if not d:
            await q.edit_message_text("Mijoz topilmadi.")
            return
        await q.edit_message_text("📤 Yuborilyapti…")
        ok, info = await sms.send_sms(d.get("telefon"), sms.build_message(d))
        if ok:
            await q.edit_message_text(f"✅ SMS yuborildi: *{d['mijoz']}*", parse_mode="Markdown")
        else:
            await q.edit_message_text(f"❌ Yuborilmadi: {info}")
    elif data == "tasdiq:edit":
        tr = ctx.user_data.get("tasdiq_transkript", "")
        ctx.user_data.pop("tasdiq", None)
        ctx.user_data["await_edit"] = True
        msg = "✏️ To'g'rilab, *matn* ko'rinishida qayta yuboring."
        if tr:
            msg += f"\n\nEshitganim: «{tr}»"
        await q.edit_message_text(msg, parse_mode="Markdown")


# ---------- Ishga tushirish ----------
async def _send_eslatma(app, r):
    d = db.mijoz_detail(r["mijoz_id"])
    if not d:
        return
    vada = str(r["vada_sana"])[:10]
    header = (f"⏰ *BUGUN TO'LOV VA'DASI!*\n\n"
              f"📝 «{r.get('izoh') or ''}»\n"
              f"📅 Va'da sanasi: {vada}\n\n")
    text = header + _malumot_text(d)
    for uid in db.xodim_ids():
        try:
            await app.bot.send_message(chat_id=uid, text=text, parse_mode="Markdown")
        except Exception:
            log.exception("eslatma yuborishda xatolik")


def _qarzdor_qatri(x):
    tel = f" · 📞 {x['telefon']}" if x["telefon"] else ""
    kun = "rental yo'q" if x["kun"] is None else f"~{round(x['kun'])} kunlik"
    bel = "🔴" if x["over"] else "🟡"
    return f"{bel} *{x['ism']}*{tel}\n   💰 {som(x['qarz'])} so'm · {kun}"


def _qarzdor_matni(lst, limit_kun, sarlavha):
    lines = [f"{sarlavha} ({len(lst)} ta)", f"_chegara: {limit_kun} kunlik ijara_\n"]
    for x in lst[:30]:
        lines.append(_qarzdor_qatri(x))
    if len(lst) > 30:
        lines.append(f"\n… va yana {len(lst) - 30} ta (to'liq ro'yxat Excelda)")
    lines.append(f"\n💰 Jami: *{som(sum(x['qarz'] for x in lst))} so'm*")
    return "\n".join(lines)


def _yig_recipients():
    """Pul yig'uvchi belgilangan bo'lsa — o'shanga, aks holda barcha xodimlarga."""
    yid = db.get_sozlama("yiguvchi_id")
    if yid and yid.lstrip("-").isdigit():
        return [int(yid)]
    return db.xodim_ids()


async def _daily_report(app):
    """Kuniga bir marta (YIGISH_SOAT dan keyin): pul yig'uvchiga qarzdorlar + chegaradan oshganlar (Excel bilan)."""
    now = db.now_tk()
    if now.hour < YIGISH_SOAT:
        return
    if db.get_sozlama("yig_oxirgi_kun") == now.date().isoformat():
        return  # bugun allaqachon yuborildi
    db.set_sozlama("yig_oxirgi_kun", now.date().isoformat())
    limit_kun = db.get_limit_kun()
    lst = db.qarzdorlar(limit_kun)
    if not lst:
        return
    over = [x for x in lst if x["over"]]
    sana = db.today_tk().isoformat()

    text1 = _qarzdor_matni(lst, limit_kun, "📋 *BUGUNGI QARZDORLAR*")
    try:
        data1 = excel.qarzdorlar_excel(lst, limit_kun, sana=sana).getvalue()
    except Exception:
        data1 = None
    text2 = data2 = None
    if over:
        text2 = _qarzdor_matni(over, limit_kun, f"🔴 *CHEGARADAN OSHGANLAR — PUL YIG'ISH*")
        try:
            data2 = excel.qarzdorlar_excel(over, limit_kun, sana=sana).getvalue()
        except Exception:
            data2 = None

    for uid in _yig_recipients():
        try:
            await app.bot.send_message(chat_id=uid, text=text1, parse_mode="Markdown")
            if data1:
                await app.bot.send_document(chat_id=uid, document=InputFile(BytesIO(data1), filename="qarzdorlar.xlsx"))
            if text2:
                await app.bot.send_message(chat_id=uid, text=text2, parse_mode="Markdown")
                if data2:
                    await app.bot.send_document(chat_id=uid, document=InputFile(BytesIO(data2), filename="chegaradan_oshgan.xlsx"))
        except Exception:
            log.exception("kunlik hisobot yuborishda xatolik")


# ============ AVTOMATIK ZAHIRA (backup) ============
BACKUP_SOAT = int(os.getenv("BACKUP_SOAT", "4"))  # kuniga shu soatdan keyin (Toshkent)
# Zaxira AYNAN shu chatga boradi (OWNER_ID o'zgarsa ham). Railway'dan o'zgartirsa bo'ladi.
BACKUP_CHAT_ID = int(os.getenv("BACKUP_CHAT_ID", "7589459697"))


def _zahira_bytes():
    """Butun bazadan izchil nusxa olib, (parol bo'lsa) qulflangan ZIP qaytaradi.
    Qaytadi: (BytesIO, fayl_nomi, parolli_bool)."""
    import sqlite3
    import tempfile
    import os as _os
    import pyzipper
    sana = db.now_tk().strftime("%Y-%m-%d_%H%M")
    tdir = tempfile.mkdtemp()
    snap = _os.path.join(tdir, "arenda.db")
    # Izchil nusxa (baza yozilayotgan bo'lsa ham) — sqlite backup API
    s = sqlite3.connect(str(db.DB_PATH))
    t = sqlite3.connect(snap)
    try:
        s.backup(t)
    finally:
        t.close()
        s.close()
    parol = os.getenv("BACKUP_PAROL") or ""
    bio = BytesIO()
    if parol:
        with pyzipper.AESZipFile(bio, "w", compression=pyzipper.ZIP_DEFLATED,
                                 encryption=pyzipper.WZ_AES) as zf:
            zf.setpassword(parol.encode())
            zf.write(snap, arcname="arenda.db")
        parolli = True
    else:
        with pyzipper.AESZipFile(bio, "w", compression=pyzipper.ZIP_DEFLATED) as zf:
            zf.write(snap, arcname="arenda.db")
        parolli = False
    bio.seek(0)
    try:
        _os.remove(snap)
        _os.rmdir(tdir)
    except Exception:
        pass
    return bio, f"zahira_{sana}.zip", parolli


async def _zahira_yubor(app, chat_id):
    bio, fn, parolli = _zahira_bytes()
    try:
        mb = len(bio.getbuffer()) / 1048576
    except Exception:
        mb = 0
    try:
        soni = len(db.mijozlar())
    except Exception:
        soni = None
    cap = (f"🛡 *Baza zaxirasi* · {db.now_tk().strftime('%d.%m.%Y %H:%M')}\n"
           f"📦 {mb:.1f} MB" + (f" · {soni} ta mijoz" if soni is not None else "") + "\n"
           + ("🔒 Parol bilan qulflangan" if parolli
              else "⚠️ Parolsiz! Railway'ga BACKUP_PAROL qo'ying."))
    await app.bot.send_document(chat_id=chat_id, document=InputFile(bio, filename=fn),
                                caption=cap, parse_mode="Markdown")


async def _daily_backup(app):
    now = db.now_tk()
    if now.hour < BACKUP_SOAT:
        return
    if db.get_sozlama("zahira_oxirgi_kun") == now.date().isoformat():
        return  # bugun allaqachon yuborildi
    # Bo'sh bazani avtomatik yubormaymiz — eski yaxshi zaxiralar ustiga tushmasin
    if _db_mijoz_soni(db.DB_PATH) <= 0:
        log.warning("avtomatik zahira o'tkazildi: baza bo'sh (0 mijoz)")
        return
    db.set_sozlama("zahira_oxirgi_kun", now.date().isoformat())
    try:
        await _zahira_yubor(app, BACKUP_CHAT_ID)
    except Exception:
        log.exception("avtomatik zahira xatolik")


# ============ HAFTALIK OSTATKA ESLATMASI (Payshanba 16:00) ============
OSTATKA_KUN  = int(os.getenv("OSTATKA_KUN", "3"))    # 0=Dushanba ... 3=Payshanba ... 6=Yakshanba
OSTATKA_SOAT = int(os.getenv("OSTATKA_SOAT", "16"))  # shu soatdan keyin (Toshkent)
OSTATKA_MATN = ("📦 *OSTATKA OLISH VAQTI KELDI*\n\n"
                "Bugun — payshanba. Iltimos, ombordagi qolgan tovarlarni (ostatka) sanab chiqing.")


def _sana_parse(s):
    """Turli formatdagi sanani 'YYYY-MM-DD' ga keltiradi. Topolmasa None."""
    import datetime as _dt
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%Y.%m.%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return _dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except Exception:
            pass
    return None


def _son_fmt(x):
    """Sonni chiroyli ko'rsatadi (butun bo'lsa kasrsiz, minglik bo'sh joy bilan)."""
    try:
        x = float(x)
    except Exception:
        return str(x)
    if x == int(x):
        return f"{int(x):,}".replace(",", " ")
    return f"{x:,.1f}".replace(",", " ")


async def _haftalik_ostatka(app):
    """Har hafta Payshanba (OSTATKA_KUN) soat OSTATKA_SOAT dan keyin BIR MARTA:
    'ostatka ol' eslatmasi yuboradi. OSTATKA_CHAT_ID berilsa — faqat o'sha chatga,
    aks holda barcha xodimlarga (+ egaga)."""
    now = db.now_tk()
    if now.weekday() != OSTATKA_KUN or now.hour < OSTATKA_SOAT:
        return
    yil, hafta = now.isocalendar()[:2]
    belgi = f"{yil}-{hafta:02d}"
    if db.get_sozlama("ostatka_oxirgi_hafta") == belgi:
        return  # bu hafta allaqachon yuborilgan
    db.set_sozlama("ostatka_oxirgi_hafta", belgi)
    matn = OSTATKA_MATN
    maxsus = os.getenv("OSTATKA_CHAT_ID", "").strip()
    if maxsus.lstrip("-").isdigit():
        oluvchilar = [int(maxsus)]
    else:
        oluvchilar = set(db.xodim_ids() or [])
        oluvchilar.add(db.OWNER_ID)
    for uid in oluvchilar:
        try:
            await app.bot.send_message(chat_id=uid, text=matn, parse_mode="Markdown")
        except Exception:
            log.exception("ostatka eslatmasi yuborishda xatolik")


async def ostatka_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Sana bilan: /ostatka 2026-12-25 -> o'sha kun OXIRIDA omborda qolgani (material bo'yicha).
    Sanasiz: 'ostatka ol' eslatmasini barcha xodimlarga yuboradi."""
    if not await guard(update):
        return
    arg = " ".join(ctx.args or "").strip()
    if arg:
        kun = _sana_parse(arg)
        if not kun:
            await update.message.reply_text(
                "Sana formati noto'g'ri.\nMasalan: `/ostatka 2026-12-25` yoki `/ostatka 25.12.2026`",
                parse_mode="Markdown")
            return
        data = db.ostatka_sana(kun)
        if not data:
            await update.message.reply_text(
                f"{kun} — ombor ma'lumoti topilmadi (ombor ro'yxati bo'sh bo'lishi mumkin).")
            return
        lines = [f"📦 *OSTATKA — {kun}*", "_(shu kun oxirida omborda qolgani)_", ""]
        for d in data:
            if d.get("donasi"):
                lines.append(f"• {d['nom']} — *{_son_fmt(d['omborda'])} m* ({_son_fmt(d['donasi'])} ta)")
            else:
                lines.append(f"• {d['nom']} — *{_son_fmt(d['omborda'])}*")
        matn = "\n".join(lines)
        # Telegram xabari uzun bo'lsa — bo'lib yuboramiz
        for i in range(0, len(matn), 3900):
            await update.message.reply_text(matn[i:i + 3900], parse_mode="Markdown")
        return
    maxsus = os.getenv("OSTATKA_CHAT_ID", "").strip()
    if maxsus.lstrip("-").isdigit():
        oluvchilar = [int(maxsus)]
    else:
        oluvchilar = set(db.xodim_ids() or [])
        oluvchilar.add(db.OWNER_ID)
    yuborildi = 0
    for uid in oluvchilar:
        try:
            await ctx.application.bot.send_message(chat_id=uid, text=OSTATKA_MATN, parse_mode="Markdown")
            yuborildi += 1
        except Exception:
            log.exception("ostatka (qo'lda) yuborishda xatolik")
    await update.message.reply_text(f"✅ Ostatka eslatmasi {yuborildi} kishiga yuborildi.")


async def zahira_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    await update.message.reply_text("⏳ Zaxira tayyorlanmoqda…")
    try:
        await _zahira_yubor(ctx.application, update.effective_chat.id)
    except Exception:
        log.exception("qo'lda zahira xatolik")
        await update.message.reply_text("❌ Zaxira yaratishda xatolik.")


def _db_mijoz_soni(path):
    """Berilgan .db faylida nechta mijoz borligini qaytaradi (xato bo'lsa -1)."""
    import sqlite3 as _s
    try:
        c = _s.connect(str(path))
        n = c.execute("SELECT COUNT(*) FROM mijozlar").fetchone()[0]
        c.close()
        return int(n)
    except Exception:
        return -1


def _tiklash_bytes_ajrat(data):
    """ZIP yoki to'g'ridan-to'g'ri .db bo'lsin — ichidan arenda.db baytlarini chiqaradi.
    Qaytadi: (db_bytes, xato_matni). Biri None bo'ladi."""
    import pyzipper
    import zipfile
    # To'g'ridan-to'g'ri SQLite fayli bo'lsa
    if data[:16] == b"SQLite format 3\x00":
        return data, None
    # ZIP bo'lsa — parolsiz, keyin BACKUP_PAROL bilan sinaymiz
    parol = (os.getenv("BACKUP_PAROL") or "").encode() or None
    for pw in (None, parol):
        if pw is None and parol is not None and data[:2] != b"PK":
            continue
        try:
            with pyzipper.AESZipFile(BytesIO(data)) as zf:
                nomlar = zf.namelist()
                ichki = next((n for n in nomlar if n.lower().endswith(".db")), None)
                if not ichki:
                    return None, "ZIP ichida .db fayl topilmadi."
                if pw is not None:
                    zf.setpassword(pw)
                return zf.read(ichki), None
        except RuntimeError:
            continue  # parol xato — keyingi urinish
        except (zipfile.BadZipFile, pyzipper.BadZipFile):
            return None, "Bu to'g'ri ZIP fayl emas."
        except Exception as e:
            last = str(e)
            continue
    return None, ("ZIP parol bilan qulflangan va parol mos kelmadi "
                  "(Railway'dagi BACKUP_PAROL bilan tekshiring).")


async def tiklash_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        return
    ctx.user_data["tiklash_kut"] = True
    await update.message.reply_text(
        "♻️ *Zaxiradan tiklash*\n\n"
        "Telegramingizdagi zaxira faylini (🛡 `zahira_...zip`) shu yerga *yuboring* "
        "(forward qiling yoki qo'shib yuboring).\n\n"
        "Men uni tekshirib, ichidagi mijozlarni bazaga qaytaraman.\n\n"
        "⚠️ Hozirgi (bo'sh) baza o'rniga o'sha fayldagi ma'lumot qo'yiladi.\n"
        "Bekor qilish: /bekor",
        parse_mode="Markdown")


async def bekor_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.user_data.pop("tiklash_kut", None):
        await update.message.reply_text("Bekor qilindi. Tiklash to'xtatildi.")


async def handle_hujjat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Admin /tiklash bosgach yuborgan zaxira faylini bazaga qaytaradi."""
    if not ctx.user_data.get("tiklash_kut"):
        return  # tiklash rejimida emasmiz — e'tibor bermaymiz
    if not db.is_admin(update.effective_user.id):
        return
    ctx.user_data.pop("tiklash_kut", None)  # bir urinish
    doc = update.message.document
    if not doc:
        await update.message.reply_text("Fayl topilmadi. Yana /tiklash bosib qayta yuboring.")
        return
    await update.message.reply_text("⏳ Fayl tekshirilyapti…")
    try:
        f = await doc.get_file()
        ba = bytes(await f.download_as_bytearray())
    except Exception:
        log.exception("tiklash: yuklab olish xatosi")
        await update.message.reply_text("❌ Faylni yuklab bo'lmadi. Qaytadan urinib ko'ring.")
        return
    db_bytes, xato = _tiklash_bytes_ajrat(ba)
    if xato:
        await update.message.reply_text("❌ " + xato + "\n\nYana /tiklash bosing.")
        return
    # Vaqtinchalik faylga yozib tekshiramiz
    import tempfile
    import os as _os
    tdir = tempfile.mkdtemp()
    tpath = _os.path.join(tdir, "tekshir.db")
    with open(tpath, "wb") as fh:
        fh.write(db_bytes)
    soni = _db_mijoz_soni(tpath)
    if soni < 0:
        await update.message.reply_text(
            "❌ Bu faylda to'g'ri baza yo'q (mijozlar jadvali topilmadi).\n"
            "Boshqa zaxira faylini yuboring. Yana /tiklash bosing.")
        try: _os.remove(tpath); _os.rmdir(tdir)
        except Exception: pass
        return
    if soni == 0:
        await update.message.reply_text(
            "⚠️ Bu zaxirada ham *0 ta mijoz*. Bu bo'sh nusxa.\n"
            "Telegramda *eski*, ichida mijozlar bor zaxirani toping "
            "(izohida «... ta mijoz» deb yozilgan bo'ladi). Yana /tiklash bosing.",
            parse_mode="Markdown")
        try: _os.remove(tpath); _os.rmdir(tdir)
        except Exception: pass
        return
    # Hozirgi bazani ehtiyot uchun saqlab, almashtiramiz
    try:
        eski_soni = _db_mijoz_soni(db.DB_PATH)
        import shutil
        try:
            shutil.copy(str(db.DB_PATH), str(db.DB_PATH) + ".tiklashdan_oldin")
        except Exception:
            pass
        for ext in ("-journal", "-wal", "-shm"):
            p = str(db.DB_PATH) + ext
            if _os.path.exists(p):
                try: _os.remove(p)
                except Exception: pass
        yangi = str(db.DB_PATH) + ".yangi"
        with open(yangi, "wb") as fh:
            fh.write(db_bytes)
        _os.replace(yangi, str(db.DB_PATH))
    except Exception:
        log.exception("tiklash: almashtirish xatosi")
        await update.message.reply_text("❌ Bazani almashtirishda xatolik.")
        return
    finally:
        try: _os.remove(tpath); _os.rmdir(tdir)
        except Exception: pass
    yangi_soni = _db_mijoz_soni(db.DB_PATH)
    await update.message.reply_text(
        f"✅ *Tiklandi!*\n\n"
        f"Qaytgan mijozlar: *{yangi_soni} ta*\n"
        f"(oldin bazada: {eski_soni} ta edi)\n\n"
        f"Tekshiring: /hisobot yoki /mijozlar",
        parse_mode="Markdown")


async def _set_commands(app):
    # Hamma ko'radigan asosiy menyu (Telegram "/" tugmasida chiqadi)
    umumiy = [
        BotCommand("qarzdorlar", "🔴 Pul yig'ish ro'yxati"),
        BotCommand("hisobot", "📊 Umumiy Excel hisobot"),
        BotCommand("mijozlar", "👥 Barcha qarzlar"),
        BotCommand("sms", "📩 Qarzdorga SMS"),
        BotCommand("kunlik", "📅 Bugungi harakatlar"),
        BotCommand("brovdan", "🔁 Brovdan olinganlar"),
        BotCommand("app", "📱 Hisobni ochish"),
        BotCommand("ilova", "🔨 Temirchi ilovasi (havola)"),
        BotCommand("xarajat", "💵 AI sarfi"),
        BotCommand("start", "ℹ️ Yordam"),
    ]
    # Admin/ega qo'shimcha ko'radigan buyruqlar
    admin_extra = umumiy + [
        BotCommand("limit", "📏 Yig'ish chegarasi"),
        BotCommand("xodimlar", "🧑‍🔧 Xodimlar"),
        BotCommand("haydovchilar", "🚚 Haydovchilar"),
        BotCommand("parol", "🔑 Ilova uchun login/parol"),
        BotCommand("tovarlar", "📋 Tovarlar ro'yxati"),
        BotCommand("nomlar", "🔤 Tovar nomlarini tekshirish"),
        BotCommand("ombor_hisobla", "🔄 Omborni qayta sanash"),
        BotCommand("xodim_qosh", "➕ Xodim qo'shish"),
        BotCommand("admin_qosh", "👑 Admin qo'shish"),
        BotCommand("ochir", "🗑 Xodim o'chirish"),
    ]
    try:
        await app.bot.set_my_commands(umumiy)
        # Adminlarga (jadvaldagilar + ega) to'liq ro'yxat
        for x in db.all_xodimlar():
            if x["rol"] == "admin":
                try:
                    await app.bot.set_my_commands(admin_extra, scope=BotCommandScopeChat(chat_id=x["id"]))
                except Exception:
                    pass
    except Exception:
        log.exception("buyruq menyusini o'rnatishda xatolik")


async def reminder_loop(app):
    while True:
        try:
            for r in db.due_eslatmalar():
                await _send_eslatma(app, r)
                db.mark_eslatma_sent(r["id"])
            await _daily_report(app)
            await _daily_backup(app)
            await _haftalik_ostatka(app)
        except Exception:
            log.exception("eslatma tekshiruvi xatolik")
        await asyncio.sleep(60)


# ============ MASHINA GPS — fon loggeri + tezlik ogohlantirish ============
GPS_TEZLIK_CHEGARA = int(os.getenv("GPS_TEZLIK_CHEGARA", "65"))
# Nazorat qilinadigan mashinalar (davlat raqami ichidagi bo'lak, vergul bilan)
GPS_NAZORAT = [s.strip() for s in os.getenv("GPS_NAZORAT", "067,240,562").split(",") if s.strip()]
_gps_oxirgi_ogoh = {}   # vid -> datetime (takror ogohlantirmaslik uchun)


def _gps_nazoratdami(nom):
    n = (nom or "").replace(" ", "")
    return any(x and x in n for x in GPS_NAZORAT)


async def gps_logger_loop(app):
    """Har ~25s GoGPS'dan mashinalar holatini olib bazaga yozadi + tezlikni nazorat qiladi."""
    from miniapp import gogps_monitoring, gogps_tayyorla
    oxirgi_tozalash = None
    while True:
        try:
            data = await gogps_monitoring()
            mashinalar = gogps_tayyorla(data) if data else []
            items = [{"vid": m["id"], "nom": m["nom"], "lat": m["lat"], "lon": m["lon"],
                      "tezlik": m["tezlik"], "course": m.get("yonalish"),
                      "ign": m.get("ign"), "vaqt": m.get("vaqt")}
                     for m in mashinalar if m.get("lat") is not None]
            if items:
                db.mgps_nuqta_saqla(items)
            now = db.now_tk()
            for m in mashinalar:
                if (m.get("tezlik") or 0) > GPS_TEZLIK_CHEGARA and _gps_nazoratdami(m.get("nom")):
                    vid = m["id"]
                    oxv = _gps_oxirgi_ogoh.get(vid)
                    if oxv and (now - oxv).total_seconds() < 300:   # 5 daqiqa debounce
                        continue
                    _gps_oxirgi_ogoh[vid] = now
                    try:
                        db.mgps_hodisa_qosh(vid, m.get("nom"), "tezlik", m["tezlik"],
                                            m["lat"], m["lon"], m.get("vaqt"))
                    except Exception:
                        log.exception("tezlik hodisasini saqlashda xato")
                    loc = db._mgps_local(m.get("vaqt"))
                    vaqt_s = loc.strftime("%H:%M") if loc else now.strftime("%H:%M")
                    harita = f"https://yandex.uz/maps/?pt={m['lon']},{m['lat']}&z=16&l=map"
                    matn = (f"🚨 *TEZLIK OSHDI* — {m.get('nom')}\n"
                            f"⚡ {int(m['tezlik'])} km/soat  (chegara {GPS_TEZLIK_CHEGARA})\n"
                            f"🕐 {vaqt_s}\n📍 {harita}")
                    try:
                        await app.bot.send_message(chat_id=db.OWNER_ID, text=matn,
                                                   parse_mode="Markdown", disable_web_page_preview=True)
                    except Exception:
                        log.exception("tezlik ogohlantirishni yuborishda xato")
            bugun = db.today_tk().isoformat()
            if oxirgi_tozalash != bugun:
                oxirgi_tozalash = bugun
                try:
                    db.mgps_tozala(14)
                except Exception:
                    pass
        except Exception:
            log.exception("gps logger xatolik")
        await asyncio.sleep(25)


async def run():
    token = os.environ["TELEGRAM_TOKEN"]
    db.init_db()
    app = ApplicationBuilder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("mijozlar", mijozlar_cmd))
    app.add_handler(CommandHandler("app", app_cmd))
    app.add_handler(CommandHandler("ilova", ilova_cmd))
    app.add_handler(CommandHandler("kunlik", kunlik_cmd))
    app.add_handler(CommandHandler("xarajat", xarajat_cmd))
    app.add_handler(CommandHandler("qarzdorlar", qarzdorlar_cmd))
    app.add_handler(CommandHandler("hisobot", hisobot_cmd))
    app.add_handler(CommandHandler("limit", limit_cmd))
    app.add_handler(CommandHandler("yiguvchi", yiguvchi_cmd))
    app.add_handler(CommandHandler("brovdan", brovdan_cmd))
    app.add_handler(CommandHandler("nomlar", nomlar_cmd))
    app.add_handler(CommandHandler("nom", nom_cmd))
    app.add_handler(CommandHandler("ombor_hisobla", ombor_hisobla_cmd))
    app.add_handler(CommandHandler("parol", parol_cmd))
    app.add_handler(CommandHandler("ostatka", ostatka_cmd))
    app.add_handler(CommandHandler("zahira", zahira_cmd))
    app.add_handler(CommandHandler("tiklash", tiklash_cmd))
    app.add_handler(CommandHandler("bekor", bekor_cmd))
    app.add_handler(CommandHandler("haydovchilar", haydovchilar_cmd))
    app.add_handler(CommandHandler("haydovchi_qosh", haydovchi_qosh_cmd))
    app.add_handler(CommandHandler("haydovchi_ochir", haydovchi_ochir_cmd))
    app.add_handler(CommandHandler("tovarlar", tovarlar_cmd))
    app.add_handler(CommandHandler("tekshir", tekshir_cmd))
    app.add_handler(CommandHandler("shablon", shablon_cmd))
    app.add_handler(CommandHandler("shablonlar", shablonlar_cmd))
    app.add_handler(CommandHandler("sms", sms_cmd))
    app.add_handler(CommandHandler("sardor_kalit", sardor_kalit_cmd))
    app.add_handler(CommandHandler("sardor_ulash", sardor_ulash_cmd))
    app.add_handler(CommandHandler("xodimlar", xodimlar_cmd))
    app.add_handler(CommandHandler("xodim_qosh", xodim_qosh_cmd))
    app.add_handler(CommandHandler("admin_qosh", admin_qosh_cmd))
    app.add_handler(CommandHandler("ochir", ochir_cmd))
    app.add_handler(CallbackQueryHandler(sardor_juft_cb, pattern=r"^sardor(ok|no):"))
    app.add_handler(CallbackQueryHandler(on_cb, pattern=r"^(pick:|picknew|delp:|delr:|delt:|dele:|tasdiq:|sms:|smsok:|smsno|loc:)"))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    app.add_handler(MessageHandler(filters.LOCATION | filters.VENUE, handle_location))
    app.add_handler(MessageHandler(filters.Sticker.ALL, handle_sticker))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_hujjat))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    port = int(os.getenv("PORT", "8080"))
    runner = aioweb.AppRunner(make_web_app(token))
    await runner.setup()
    site = aioweb.TCPSite(runner, "0.0.0.0", port)

    await app.initialize()
    await app.start()

    # TV monitor himoyasi kafolati: PIN/kalit yo'q bo'lsa — hech qachon ochiq qolmasin.
    # Avtomatik PIN yaratamiz va egaga Telegram orqali yuboramiz.
    try:
        if not (db.get_sozlama("tv_pin") or os.getenv("TV_KEY")):
            import secrets as _sec
            yangi_pin = str(_sec.randbelow(900000) + 100000)  # 6 xonali
            db.set_sozlama("tv_pin", yangi_pin)
            try:
                await app.bot.send_message(
                    db.OWNER_ID,
                    f"🔐 TV monitor himoyasi yoqildi.\n\n"
                    f"TV ekran uchun PIN: *{yangi_pin}*\n\n"
                    "TV/monitorda sahifa ochilganda shu PINni bir marta kiriting. "
                    "Keyin o'sha qurilmada eslab qoladi. O'zgartirish — TV ekranidagi ⚙️ tugma.",
                    parse_mode="Markdown")
            except Exception:
                log.exception("TV PIN xabari yuborilmadi")
            log.info("TV PIN avtomatik yaratildi va egaga yuborildi.")
    except Exception:
        log.exception("TV PIN kafolati xatolik")

    # Bir martalik: "Balka 3m" va "Balka 3 m" ni bitta "Balka 3 m" ga birlashtirish
    try:
        if db.get_sozlama("mig_balka_3m") != "1":
            r = db.rename_mahsulot("Balka 3m", "Balka 3 m")
            db.set_sozlama("mig_balka_3m", "1")
            log.info("Balka birlashtirildi: %s", r)
            try:
                await app.bot.send_message(
                    db.OWNER_ID,
                    f"✅ «Balka 3m» va «Balka 3 m» bitta «Balka 3 m» ga birlashtirildi "
                    f"({r.get('partiya', 0)} ta chiqish, {r.get('zakaz', 0)} ta buyurtma).")
            except Exception:
                pass
    except Exception:
        log.exception("Balka birlashtirish xatolik")

    # Bir martalik: trubalarni METRda omborga kiritish + truba (dona) soni (2026-12-31)
    try:
        if db.get_sozlama("mig_ombor_truba_v2") != "1":
            # (nom, metr, truba_soni)
            _trubalar = [
                ("48/2 truba", 8730, 791), ("48/4 truba", 2460, 211),
                ("32 truba", 3648, 304), ("25 truba", 4256, 532),
                ("57 truba", 3552, 296), ("60 truba", 2400, 200),
                ("20lik truba", 6834, 575),
            ]
            _hisobot = []
            for _nom, _metr, _dona in _trubalar:
                try:
                    db.ombor_meta_set(_nom, total_m=_metr, donasi=_dona)
                    _hisobot.append(f"{_nom}: {_metr} m ({_dona} ta)")
                except Exception:
                    log.exception("ombor truba kiritish: %s", _nom)
            db.set_sozlama("mig_ombor_truba_v2", "1")
            try:
                await app.bot.send_message(
                    db.OWNER_ID,
                    "✅ Trubalar metrda kiritildi (jami 31 880 m / 2909 ta):\n" + "\n".join(_hisobot))
            except Exception:
                pass
    except Exception:
        log.exception("ombor truba migratsiya xatolik")

    # Bir martalik: 57 (uzunlik aralash) tuzatish + 60 ni stenka bo'yicha 2 ga bo'lish
    try:
        if db.get_sozlama("mig_ombor_truba_v3") != "1":
            db.ombor_meta_set("57 truba", total_m=3142, donasi=296)       # 91x12 + 205x10
            db.ombor_meta_set("60 truba 3mm", total_m=1092, donasi=91)    # 91x12
            db.ombor_meta_set("60 truba 2.8mm", total_m=1308, donasi=109) # 109x12
            _eski = db.ombor_by_name("60 truba")   # eski birlashgan 60 truba (bo'lsa) o'chadi
            if _eski:
                db.ombor_delete(_eski)
            db.set_sozlama("mig_ombor_truba_v3", "1")
            try:
                await app.bot.send_message(
                    db.OWNER_ID,
                    "✅ Tuzatildi:\n"
                    "• 57 truba → 3142 m (296 ta)\n"
                    "• 60 truba 3mm → 1092 m (91 ta)\n"
                    "• 60 truba 2.8mm → 1308 m (109 ta)")
            except Exception:
                pass
    except Exception:
        log.exception("ombor truba v3 migratsiya xatolik")

    await site.start()

    url = webapp_url()
    if url:
        try:
            await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="📊 Hisob", web_app=WebAppInfo(url=url)))
            log.info("Mini App ulandi: %s", url)
        except Exception:
            log.exception("menyu tugmasi xatolik")

    await app.updater.start_polling()
    asyncio.create_task(reminder_loop(app))
    asyncio.create_task(gps_logger_loop(app))
    await _set_commands(app)
    log.info("Ijara boti + Mini App ishga tushdi (port %s).", port)
    await asyncio.Event().wait()


def main():
    asyncio.run(run())


if __name__ == "__main__":
    main()
