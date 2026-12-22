"""Mijoz hisobotini Excel (.xlsx) qilib beradi."""
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


BRAND = "1F4B45"
LIGHT = "EEF2F0"
REDBG = "F6E1DA"
REDINK = "B24A31"
_thin = Side(style="thin", color="D9DFDD")
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)


def _dmy(s):
    s = str(s or "")[:10]
    p = s.split("-")
    return f"{p[2]}.{p[1]}.{p[0][2:]}" if len(p) == 3 else s


def _som(n):
    n = n or 0
    if n == int(n):
        return f"{int(n):,}".replace(",", " ")
    return f"{round(n, 2):,}".replace(",", " ")


def _status_uz(s):
    return {"faol": "Faol", "nofaol": "Nofaol", "sotuv": "Sotuv"}.get(s, "-")


def _banner(ws, text, row, span=8, fill=BRAND, color="FFFFFF", size=13):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    c = ws.cell(row=row, column=1, value=text)
    c.font = Font(bold=True, color=color, size=size)
    c.fill = PatternFill("solid", fgColor=fill)
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 22


def _header_row(ws, row, heads):
    for i, h in enumerate(heads, 1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor=LIGHT)
        c.border = BORDER
        c.alignment = Alignment(horizontal="center", vertical="center")


def mijoz_excel(d, dan=None, gacha=None, **_kw):
    wb = Workbook()
    ws = wb.active
    ws.title = "Hisobot"
    ws.column_dimensions["A"].width = 6
    for c in "BCDEFGH":
        ws.column_dimensions[c].width = 15
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["I"].width = 16
    ws.column_dimensions["J"].width = 22
    ws.column_dimensions["K"].width = 20

    def title(text, row, span=8, fill=BRAND, color="FFFFFF", size=13):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
        c = ws.cell(row=row, column=1, value=text)
        c.font = Font(bold=True, color=color, size=size)
        c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[row].height = 22

    r = 1
    kes = d.get("kesim_sana")
    bosh = f"MIJOZ: {d['mijoz']}"
    if kes:
        bosh += f"   —   {_dmy(kes)} HOLATIGA"
    title(bosh, r); r += 1
    for lbl, val in [("Telefon", d.get("telefon") or "-"), ("Manzil", d.get("adres") or "-"),
                     ("Status", _status_uz(d.get("status")))]:
        ws.cell(row=r, column=1, value=lbl).font = Font(bold=True)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
        ws.cell(row=r, column=2, value=val)
        r += 1
    r += 1

    # Partiyalar jadvali
    title("PARTIYALAR (chiqgan mollar)", r, span=11); r += 1
    heads = ["№", "Mahsulot", "Jami", "Qolgan", "Birlik", "Kunlik narx", "Chiqgan sana", "Kun", "Summa (so'm)", "Manzil", "Brovdan (kim)"]
    for i, h in enumerate(heads, 1):
        c = ws.cell(row=r, column=i, value=h)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor=LIGHT)
        c.border = BORDER
        c.alignment = Alignment(horizontal="center")
    r += 1
    # Chiqishlar — chiqgan sana bo'yicha tartiblangan (avval partiya raqami bo'yicha edi)
    _parts = sorted(d.get("partiyalar", []),
                    key=lambda p: (str(p.get("chiqgan_sana") or "")[:10], p.get("partiya_raqam") or 0))
    for p in _parts:
        # Kun: hali qolgani bo'lsa — bugungacha; to'liq qaytgan bo'lsa —
        # ishlagan kuni (eng oxirgi qaytarishgacha), 0 bo'lib qolmasin.
        _q = p.get("qaytarishlar") or []
        if (p.get("qolgan") or 0) > 0:
            kun_korset = p.get("kunlar") or 0
        elif _q:
            kun_korset = max((x.get("kun") or 0) for x in _q)
        else:
            kun_korset = p.get("kunlar") or 0
        row = [p["partiya_raqam"], p["mahsulot"], p["miqdor"], p["qolgan"], p.get("birlik") or "ta",
               p["kunlik_narx"], _dmy(p["chiqgan_sana"]), kun_korset, round(p["narx"], 2),
               p.get("manzil") or "—", p.get("brov_kim") or "—"]
        for i, v in enumerate(row, 1):
            c = ws.cell(row=r, column=i, value=v)
            c.border = BORDER
            if i in (3, 4, 6, 8, 9):
                c.alignment = Alignment(horizontal="right")
        r += 1
    r += 1

    # Manzillar bo'yicha (qolgan tovarlar qaysi manzilda)
    manzillar = d.get("manzillar") or []
    if any(m.get("manzil") != "Manzil belgilanmagan" for m in manzillar):
        title("MANZILLAR BO'YICHA (qolgan)", r, span=11); r += 1
        for m in manzillar:
            ws.cell(row=r, column=1, value=f"📍 {m['manzil']}").font = Font(bold=True)
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
            c = ws.cell(row=r, column=7, value=f"{_som(m['qolgan_dona'])} dona")
            c.font = Font(bold=True); c.alignment = Alignment(horizontal="right")
            for col in range(1, 12):
                ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
            r += 1
            for it in m["items"]:
                ws.cell(row=r, column=2, value=it["mahsulot"]).border = BORDER
                cc = ws.cell(row=r, column=3, value=it["qolgan"]); cc.border = BORDER
                cc.alignment = Alignment(horizontal="right")
                cs = ws.cell(row=r, column=8, value=round(it["narx"], 2)); cs.border = BORDER
                cs.alignment = Alignment(horizontal="right")
                r += 1
        r += 1

    # Qaytarishlar — har bir qaytarish uchun: necha dona, necha kun ishladi,
    # kunlik narx va shu qaytarishning summasi (o'zimiz hisoblamasligimiz uchun)
    rets = [(p, rr) for p in d.get("partiyalar", []) for rr in p.get("qaytarishlar", [])]
    # Sana bo'yicha tartiblaymiz (avval partiya tartibida aralash chiqardi)
    rets.sort(key=lambda pr: (str(pr[1].get("qaytgan_sana") or ""), pr[0].get("partiya_raqam") or 0))
    if rets:
        title("QAYTARISHLAR (qaytarilgan tovarlar hisobi)", r, span=9); r += 1
        heads2 = ["Partiya", "Mahsulot", "Soni", "Chiqgan sana", "Qaytgan sana",
                  "Kun", "Kunlik narx", "Summa (so'm)", "Brovdan (kim)"]
        for i, h in enumerate(heads2, 1):
            c = ws.cell(row=r, column=i, value=h)
            c.font = Font(bold=True); c.fill = PatternFill("solid", fgColor=LIGHT); c.border = BORDER
            c.alignment = Alignment(horizontal="center")
        r += 1
        jami_ret = 0.0
        for p, rr in rets:
            qator = [p["partiya_raqam"], p["mahsulot"], rr.get("miqdor"),
                     _dmy(p.get("chiqgan_sana")), _dmy(rr.get("qaytgan_sana")),
                     rr.get("kun"), rr.get("kunlik_narx") if rr.get("kunlik_narx") is not None else p.get("kunlik_narx"),
                     round(rr.get("summa") or 0), p.get("brov_kim") or "—"]
            for i, v in enumerate(qator, 1):
                c = ws.cell(row=r, column=i, value=v); c.border = BORDER
                if i in (3, 6, 7, 8):
                    c.alignment = Alignment(horizontal="right")
            jami_ret += (rr.get("summa") or 0)
            r += 1
        # Jami
        c = ws.cell(row=r, column=1, value="JAMI (qaytarilganlar)")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        c.font = Font(bold=True)
        cs = ws.cell(row=r, column=8, value=round(jami_ret)); cs.font = Font(bold=True)
        cs.alignment = Alignment(horizontal="right")
        for col in range(1, 10):
            ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
        r += 2

    # To'lovlar
    if d.get("tolovlar"):
        title("TO'LOVLAR (predoplata)", r); r += 1
        for p in d["tolovlar"]:
            ws.cell(row=r, column=1, value=_dmy(p["sana"]))
            ws.cell(row=r, column=2, value=(p.get("izoh") or "to'lov"))
            ws.cell(row=r, column=3, value=round(p["summa"])).alignment = Alignment(horizontal="right")
            r += 1
        r += 1

    # Qo'shimcha (yo'lkira / remont)
    if d.get("qoshimcha"):
        title("QO'SHIMCHA (yo'lkira / remont)", r); r += 1
        for q in d["qoshimcha"]:
            ws.cell(row=r, column=1, value=_dmy(q["sana"]))
            ws.cell(row=r, column=2, value=("Yo'lkira" if q["tur"] == "yolkira" else "Remont"))
            ws.cell(row=r, column=3, value=round(q["summa"])).alignment = Alignment(horizontal="right")
            r += 1
        r += 1

    # Qayd (o'zimiz uchun)
    qayd = (d.get("qayd") or "").strip()
    if qayd:
        title("QAYD (o'zimiz uchun)", r, span=11); r += 1
        for satr in qayd.split("\n"):
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
            c = ws.cell(row=r, column=1, value=satr)
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            r += 1
        r += 1

    # Yakuniy hisob
    title("YAKUNIY HISOB", r); r += 1
    rows = [("Hisoblangan (ijara)", d.get("hisoblangan", 0)),
            ("Yo'lkira", d.get("yolkira", 0)),
            ("Remont", d.get("remont", 0)),
            ("To'langan", d.get("tolangan", 0)),
            ("QOLGAN QARZ", d.get("qolgan_qarz", 0))]
    for lbl, val in rows:
        bold = lbl == "QOLGAN QARZ"
        c1 = ws.cell(row=r, column=1, value=lbl)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        c1.font = Font(bold=bold)
        c3 = ws.cell(row=r, column=3, value=f"{_som(val)} so'm")
        c3.font = Font(bold=bold)
        c3.alignment = Alignment(horizontal="right")
        if bold:
            for col in (1, 2, 3):
                ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
        r += 1

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def umumiy_excel(mlist, sana=None, mahsulotlar=None, brovdan=None):
    """Butun mijozlar bazasi. Har mahsulot uchun alohida ustun — mijozda nechta borligi.
    brovdan: [{kim, jami}] — pastda alohida ko'rsatiladi."""
    from openpyxl.utils import get_column_letter
    mahsulotlar = mahsulotlar or []
    wb = Workbook()
    ws = wb.active
    ws.title = "Umumiy"
    for c, w in {"A": 5, "B": 24, "C": 16, "D": 9, "E": 11, "F": 15, "G": 14, "H": 16}.items():
        ws.column_dimensions[c].width = w
    for idx in range(len(mahsulotlar)):
        ws.column_dimensions[get_column_letter(9 + idx)].width = 12

    r = 1
    span = 8 + len(mahsulotlar)
    sarlavha = "UMUMIY MIJOZLAR RO'YXATI"
    if sana:
        sarlavha += f" ({_dmy(sana)})"
    _banner(ws, sarlavha, r, span=max(8, span)); r += 1
    heads = ["№", "Mijoz", "Telefon", "Status", "Qolgan dona", "Hisoblangan", "To'langan", "Qolgan qarz"] + list(mahsulotlar)
    _header_row(ws, r, heads); r += 1

    n = 0
    t_his = t_tol = t_qarz = 0.0
    col_tot = {nom: 0.0 for nom in mahsulotlar}
    for m in mlist:
        n += 1
        t_his += m.get("jami", 0) or 0
        t_tol += m.get("tolangan", 0) or 0
        t_qarz += m.get("qolgan_qarz", 0) or 0
        vals = [n, m.get("mijoz", ""), m.get("telefon") or "-", _status_uz(m.get("status")),
                m.get("jami_qolgan", 0), round(m.get("jami", 0) or 0),
                round(m.get("tolangan", 0) or 0), round(m.get("qolgan_qarz", 0) or 0)]
        omap = m.get("ostatka_map") or {}
        for nom in mahsulotlar:
            q = omap.get(nom, 0) or 0
            col_tot[nom] += q
            vals.append("" if not q else (int(q) if q == int(q) else round(q, 1)))
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=i, value=v)
            c.border = BORDER
            if i in (5, 6, 7, 8):
                c.alignment = Alignment(horizontal="right")
            if i >= 9:
                c.alignment = Alignment(horizontal="center")
        r += 1

    # Jami qatori
    ws.cell(row=r, column=1, value="JAMI").font = Font(bold=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    for i, v in [(6, t_his), (7, t_tol), (8, t_qarz)]:
        c = ws.cell(row=r, column=i, value=round(v))
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="right")
    for idx, nom in enumerate(mahsulotlar):
        q = col_tot.get(nom, 0)
        c = ws.cell(row=r, column=9 + idx, value=("" if not q else (int(q) if q == int(q) else round(q, 1))))
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center")
    for col in range(1, span + 1):
        ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
    r += 1

    # --- Pastda: YAKUNIY — O'zimizniki + Brovdan (Alisher akadan olingan) alohida ---
    # Mahsulot ustunlari bo'lsa — ularning yig'indisi; bo'lmasa — har mijozning jami_qolgan yig'indisi
    jami_arend = sum(col_tot.values()) if mahsulotlar else sum((m.get("jami_qolgan") or 0) for m in mlist)
    ja = jami_arend
    ja = int(ja) if ja == int(ja) else round(ja, 1)
    jb = sum(b["jami"] for b in (brovdan or []))
    jb = int(jb) if jb == int(jb) else round(jb, 1)
    r += 1
    c = ws.cell(row=r, column=1, value="YAKUNIY (hozir tashqarida):")
    c.font = Font(bold=True, size=12)
    r += 1
    c = ws.cell(row=r, column=1, value=(f"O'zimizniki: {ja}" if mahsulotlar else f"Jami tashqarida: {ja} dona"))
    c.font = Font(bold=True, size=12, color="1F7A4D")
    r += 1
    if brovdan:
        c = ws.cell(row=r, column=1, value=f"Brovdan: {jb}")
        c.font = Font(bold=True, size=12, color="C8901E")
        r += 1
        for b in brovdan:
            q = b["jami"]
            q = int(q) if q == int(q) else round(q, 1)
            ws.cell(row=r, column=1, value=f"   ▪ {b['kim']}: {q}")
            r += 1

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def qarzdorlar_excel(qlist, limit_kun, sana=None):
    """Qarzdorlar ro'yxati (db.qarzdorlar() natijasi). Chegaradan oshganlar qizil belgilanadi."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Qarzdorlar"
    for c, w in {"A": 5, "B": 14, "C": 24, "D": 16, "E": 16, "F": 14, "G": 13, "H": 10}.items():
        ws.column_dimensions[c].width = w

    r = 1
    sarlavha = f"QARZDORLAR RO'YXATI · chegara {limit_kun} kunlik ijara"
    if sana:
        sarlavha += f" ({_dmy(sana)})"
    _banner(ws, sarlavha, r, span=8); r += 1
    heads = ["№", "Holat", "Mijoz", "Telefon", "Qarz (so'm)", "Kunlik ijara", "Necha kunlik", "Status"]
    _header_row(ws, r, heads); r += 1

    n = 0
    t_qarz = 0.0
    for x in qlist:
        n += 1
        t_qarz += x.get("qarz", 0) or 0
        over = x.get("over")
        holat = "Yig'ish kerak" if over else "Kuzatuvda"
        kun = "rental yo'q" if x.get("kun") is None else round(x["kun"])
        vals = [n, holat, x.get("ism", ""), x.get("telefon") or "-",
                round(x.get("qarz", 0) or 0), round(x.get("rate", 0) or 0),
                kun, _status_uz(x.get("status"))]
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=i, value=v)
            c.border = BORDER
            if i in (5, 6, 7):
                c.alignment = Alignment(horizontal="right")
            if over:
                c.fill = PatternFill("solid", fgColor=REDBG)
                if i == 2:
                    c.font = Font(bold=True, color=REDINK)
        r += 1

    # Jami qatori
    ws.cell(row=r, column=1, value="JAMI").font = Font(bold=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    c = ws.cell(row=r, column=5, value=round(t_qarz))
    c.font = Font(bold=True)
    c.alignment = Alignment(horizontal="right")
    for col in range(1, 9):
        ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def brov_excel(groups, sana=None):
    """Brovdan olinganlar: kimdan qaysi tovardan qancha, qancha qaytarilgan."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Brovdan"
    for c, w in {"A": 5, "B": 22, "C": 22, "D": 12, "E": 12, "F": 12, "G": 14, "H": 22}.items():
        ws.column_dimensions[c].width = w
    r = 1
    sarl = "BROVDAN OLINGANLAR (boshqadan olib turilgan)"
    if sana:
        sarl += f" · {_dmy(sana)}"
    _banner(ws, sarl, r, span=8); r += 1
    _header_row(ws, r, ["№", "Kimdan", "Mahsulot", "Olingan", "Qaytarilgan", "Qolgan", "Sana", "Izoh"]); r += 1
    n = 0
    t_olindi = t_qolgan = 0.0
    for g in groups:
        for b in g["items"]:
            n += 1
            t_olindi += float(b["miqdor"])
            t_qolgan += float(b["qolgan"])
            vals = [n, g["kim"], b["mahsulot"], b["miqdor"], b["qaytgan"], b["qolgan"],
                    _dmy(b["sana"]), b.get("izoh") or "—"]
            for i, v in enumerate(vals, 1):
                c = ws.cell(row=r, column=i, value=v)
                c.border = BORDER
                if i in (4, 5, 6):
                    c.alignment = Alignment(horizontal="right")
                if i == 6 and float(b["qolgan"]) > 0:
                    c.fill = PatternFill("solid", fgColor=REDBG)
                    c.font = Font(bold=True, color=REDINK)
            r += 1
    ws.cell(row=r, column=1, value="JAMI").font = Font(bold=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    for i, v in [(4, t_olindi), (6, t_qolgan)]:
        c = ws.cell(row=r, column=i, value=round(v, 2))
        c.font = Font(bold=True); c.alignment = Alignment(horizontal="right")
    for col in range(1, 9):
        ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def faktura_excel(mijoz_ism, dan, gacha, items, mxik, nomer=None):
    """Rasmiy faktura (perechisleniya). items: [{faktura_nom, soni, jami(112%)}]."""
    from openpyxl.styles import Font as _F, Alignment as _A, Border as _B, Side as _S, PatternFill as _P
    wb = Workbook()
    ws = wb.active
    ws.title = "Faktura"
    thin = _S(style="thin", color="808080")
    BRD = _B(left=thin, right=thin, top=thin, bottom=thin)
    HDR = _P("solid", fgColor="D9E1F2")
    bold = _F(bold=True)
    ctr = _A(horizontal="center", vertical="center", wrap_text=True)
    rght = _A(horizontal="right", vertical="center")

    ws.merge_cells("A1:I1")
    ws["A1"] = f"HISOBVARAQ-FAKTURA{(' № ' + str(nomer)) if nomer else ''}"
    ws["A1"].font = _F(bold=True, size=13)
    ws["A1"].alignment = _A(horizontal="center")
    ws.merge_cells("A2:I2")
    ws["A2"] = f"Yetkazib beruvchi: TEMIRCHI   ·   Xaridor: {mijoz_ism}   ·   Davr: {_dmy(dan)} - {_dmy(gacha)}"
    ws["A2"].alignment = _A(horizontal="center")
    ws["A2"].font = _F(size=10, color="555555")

    heads = ["№", "Mahsulot nomi", "MXIK kodi", "O'lchov birligi", "Soni",
             "Narxi (NDSsiz)", "Summa (NDSsiz)", "NDS 12%", "Jami (NDS bilan)"]
    r = 4
    for i, h in enumerate(heads, 1):
        c = ws.cell(row=r, column=i, value=h)
        c.font = bold; c.fill = HDR; c.border = BRD; c.alignment = ctr

    r = 5
    t_ndssiz = t_nds = t_jami = 0
    for i, it in enumerate(items, 1):
        jami = it["jami"]                 # 112%
        ndssiz = round(jami / 1.12)       # 100%
        nds = jami - ndssiz               # 12%
        soni = it["soni"] or 1
        narx = round(ndssiz / soni) if soni else ndssiz
        t_ndssiz += ndssiz; t_nds += nds; t_jami += jami
        _nomkun = it["faktura_nom"] + (" (за " + str(it.get("kun", 0)) + " дней)" if it.get("kun") else "")
        row = [i, _nomkun, mxik, "hizmat korsatish", soni, narx, ndssiz, nds, jami]
        for j, v in enumerate(row, 1):
            c = ws.cell(row=r, column=j, value=v); c.border = BRD
            if j in (5, 6, 7, 8, 9):
                c.alignment = rght
            elif j == 3:
                c.alignment = _A(wrap_text=True, vertical="center")
            else:
                c.alignment = _A(vertical="center")
        r += 1
    # JAMI
    ws.cell(row=r, column=1, value="JAMI").font = bold
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    for col, val in [(7, t_ndssiz), (8, t_nds), (9, t_jami)]:
        c = ws.cell(row=r, column=col, value=val); c.font = bold; c.alignment = rght
    for c in range(1, 10):
        ws.cell(row=r, column=c).fill = HDR; ws.cell(row=r, column=c).border = BRD

    for k, v in {"A": 5, "B": 26, "C": 42, "D": 16, "E": 8, "F": 15, "G": 16, "H": 13, "I": 17}.items():
        ws.column_dimensions[k].width = v
    ws.row_dimensions[4].height = 30
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def davr_excel(dv):
    """Davr (akt-sverka) hisoboti: boshlang'ich qarz, davrdagi harakatlar, yakuniy qarz."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Davr hisoboti"
    ws.column_dimensions["A"].width = 12
    for c in "BCDEFGH":
        ws.column_dimensions[c].width = 15
    ws.column_dimensions["C"].width = 22

    r = 1
    _banner(ws, f"MIJOZ: {dv.get('mijoz','')}   —   {_dmy(dv.get('dan'))} – {_dmy(dv.get('gacha'))} DAVR HISOBOTI", r, span=8)
    r += 1
    for lbl, val in [("Telefon", dv.get("telefon") or "-"), ("Manzil", dv.get("adres") or "-")]:
        ws.cell(row=r, column=1, value=lbl).font = Font(bold=True)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
        ws.cell(row=r, column=2, value=val)
        r += 1
    r += 1

    def _pul_satr(lbl, val, kuchli=True):
        nonlocal r
        c1 = ws.cell(row=r, column=1, value=lbl)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        c1.font = Font(bold=kuchli, size=12 if kuchli else 11)
        c3 = ws.cell(row=r, column=3, value=f"{_som(val)} so'm")
        c3.font = Font(bold=kuchli, size=12 if kuchli else 11)
        c3.alignment = Alignment(horizontal="right")
        if kuchli:
            for col in (1, 2, 3):
                ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=LIGHT)
        r += 1

    # Boshlang'ich qarz
    _pul_satr(f"BOSHLANG'ICH QARZ ({_dmy(dv.get('dan'))} ga)", dv.get("boshlang_qarz", 0))
    r += 1

    # CHIQISH (ijaraga berilgan)
    _banner(ws, "➕ CHIQISH (ijaraga berilgan)", r, span=8); r += 1
    if dv.get("chiqishlar"):
        _header_row(ws, r, ["Sana", "Partiya", "Mahsulot", "Soni", "Birlik", "Kunlik narx", "Manzil", "Brovdan"]); r += 1
        for x in dv["chiqishlar"]:
            row = [_dmy(x["sana"]), x.get("partiya_raqam"), x.get("mahsulot"), x.get("miqdor"),
                   x.get("birlik") or "ta", x.get("kunlik_narx"), x.get("manzil") or "—", x.get("brov_kim") or "—"]
            for i, v in enumerate(row, 1):
                c = ws.cell(row=r, column=i, value=v); c.border = BORDER
                if i in (4, 6):
                    c.alignment = Alignment(horizontal="right")
            r += 1
    else:
        ws.cell(row=r, column=1, value="— bu davrda chiqish bo'lmagan"); r += 1
    r += 1

    # QAYTARISH
    _banner(ws, "📥 QAYTARISH", r, span=8); r += 1
    if dv.get("qaytarishlar"):
        _header_row(ws, r, ["Sana", "Partiya", "Mahsulot", "Soni", "Birlik", "Brovdan"]); r += 1
        for x in dv["qaytarishlar"]:
            row = [_dmy(x["sana"]), x.get("partiya_raqam"), x.get("mahsulot"), x.get("miqdor"),
                   x.get("birlik") or "ta", x.get("brov_kim") or "—"]
            for i, v in enumerate(row, 1):
                c = ws.cell(row=r, column=i, value=v); c.border = BORDER
                if i == 4:
                    c.alignment = Alignment(horizontal="right")
            r += 1
    else:
        ws.cell(row=r, column=1, value="— bu davrda qaytarish bo'lmagan"); r += 1
    r += 1

    # TO'LOVLAR
    _banner(ws, "💵 TO'LOVLAR (kirim)", r, span=8); r += 1
    if dv.get("tolovlar"):
        _header_row(ws, r, ["Sana", "Izoh", "Summa (so'm)"]); r += 1
        for x in dv["tolovlar"]:
            ws.cell(row=r, column=1, value=_dmy(x["sana"])).border = BORDER
            ws.cell(row=r, column=2, value=x.get("izoh") or "to'lov").border = BORDER
            c = ws.cell(row=r, column=3, value=round(x.get("summa") or 0)); c.border = BORDER
            c.alignment = Alignment(horizontal="right")
            r += 1
        ws.cell(row=r, column=2, value="Davr jami to'lov").font = Font(bold=True)
        c = ws.cell(row=r, column=3, value=round(dv.get("tolangan_davr") or 0))
        c.font = Font(bold=True); c.alignment = Alignment(horizontal="right")
        r += 1
    else:
        ws.cell(row=r, column=1, value="— bu davrda to'lov bo'lmagan"); r += 1
    r += 1

    # QO'SHIMCHA
    if dv.get("qoshimcha"):
        _banner(ws, "QO'SHIMCHA (yo'lkira / remont)", r, span=8); r += 1
        _header_row(ws, r, ["Sana", "Tur", "Summa (so'm)"]); r += 1
        for x in dv["qoshimcha"]:
            ws.cell(row=r, column=1, value=_dmy(x["sana"])).border = BORDER
            ws.cell(row=r, column=2, value=("Yo'lkira" if x["tur"] == "yolkira" else "Remont")).border = BORDER
            c = ws.cell(row=r, column=3, value=round(x.get("summa") or 0)); c.border = BORDER
            c.alignment = Alignment(horizontal="right")
            r += 1
        r += 1

    # YAKUNIY QARZ
    _pul_satr(f"YAKUNIY QARZ ({_dmy(dv.get('gacha'))} ga)", dv.get("oxirgi_qarz", 0))

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio
