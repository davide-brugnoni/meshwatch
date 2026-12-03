"""Immagini per Telegram: mappa statica con traccia, ultima posizione, gateway e ripetitori.

Servono per vedere da fuori casa quello che mostra la pagina, senza esporla su Internet.
Le immagini si disegnano con Pillow. Se manca, il bot risponde in testo. Le tessere delle mappe passano dalla cache del Raspberry (tiles.py),
la stessa usata dalla pagina, con le stesse regole di OpenStreetMap.
"""
import asyncio
import importlib.util
import io
import math
import os
import unicodedata

TILE = 256
PALETTE = ["#2f80ed", "#e5484d", "#3ccf8e", "#f2994a", "#9b51e0", "#00a3bf", "#d6409f", "#8d6e63"]
INK = "#1f2937"
FONT_PATHS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/TTF/DejaVuSans.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans.ttf")


def available():
    return importlib.util.find_spec("PIL") is not None


_fonts = {}


def has_full_font():
    """True con DejaVu (lettere accentate); il font incluso in Pillow ha solo quelle senza accento."""
    return any(os.path.exists(p) for p in FONT_PATHS)


def safe_text(text):
    """Testo che il font sa scrivere: senza DejaVu "Città –" diventa "Citta -" invece di quadratini."""
    if has_full_font():
        return text
    text = text.replace("–", "-").replace("—", "-").replace("’", "'").replace("°", " gradi")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def font(size):
    """Font con le lettere accentate: DejaVu se c'è, altrimenti quello incluso in Pillow."""
    if size in _fonts:
        return _fonts[size]
    from PIL import ImageFont
    f = None
    for p in FONT_PATHS:
        if os.path.exists(p):
            try:
                f = ImageFont.truetype(p, size)
                break
            except OSError:
                pass
    if f is None:
        try:
            f = ImageFont.load_default(size=size)   # Pillow >= 10.1
        except TypeError:
            f = ImageFont.load_default()
    _fonts[size] = f
    return f


def _rgb(color, alpha=None):
    c = (color or "#2f80ed").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        rgb = tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        rgb = (47, 128, 237)
    return rgb + (alpha,) if alpha is not None else rgb


def _text_w(draw, text, f):
    return draw.textbbox((0, 0), text, font=f)[2]


# ---------------------------------------------------------------- mappe
def _px(lat, lon, z):
    lat = max(-85.0511, min(85.0511, lat))
    n = TILE * 2 ** z
    x = (lon + 180) / 360 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def _fit_zoom(points, w, h, max_z=16):
    for z in range(max_z, 1, -1):
        xy = [_px(la, lo, z) for la, lo in points]
        if (max(x for x, _ in xy) - min(x for x, _ in xy) <= w
                and max(y for _, y in xy) - min(y for _, y in xy) <= h):
            return z
    return 2


async def static_map(get_tile, tracks=(), markers=(), width=1000, height=760, max_zoom=16):
    """JPEG della zona che contiene tutto quello da disegnare. Ritorna None se non c'è nulla.
    get_tile(z, x, y) -> bytes (async); se fallisce la tessera resta grigia.
    tracks:  [{color, points: [(lat, lon)], label?}]
    markers: [{lat, lon, color, label?, shape: 'dot'|'diamond'|'square', size?, fit?}]"""
    def valid(pts):
        return [(la, lo) for la, lo in pts if la is not None and lo is not None and (la or lo)]
    # i segnaposto con fit=False (ripetitori, gateway) non allargano la zona: compaiono se ci stanno
    pts = valid([p for t in tracks for p in t["points"]]
                + [(m["lat"], m["lon"]) for m in markers if m.get("fit", True)])
    if not pts:
        pts = valid([(m["lat"], m["lon"]) for m in markers])
    if not pts:
        return None
    pad = 70
    z = _fit_zoom(pts, width - 2 * pad, height - 2 * pad, max_zoom)
    if len(set(pts)) == 1:
        z = min(max_zoom, 15)
    xy = [_px(la, lo, z) for la, lo in pts]
    cx = (max(x for x, _ in xy) + min(x for x, _ in xy)) / 2
    cy = (max(y for _, y in xy) + min(y for _, y in xy)) / 2
    ox, oy = cx - width / 2, cy - height / 2
    n = 2 ** z
    tiles = [(tx, ty) for tx in range(math.floor(ox / TILE), math.floor((ox + width - 1) / TILE) + 1)
             for ty in range(math.floor(oy / TILE), math.floor((oy + height - 1) / TILE) + 1) if 0 <= ty < n]

    async def one(tx, ty):
        try:
            return (tx, ty), await get_tile(z, tx % n, ty)
        except Exception:
            return (tx, ty), None
    got = await asyncio.gather(*(one(tx, ty) for tx, ty in tiles))
    missing = sum(1 for _, data in got if data is None)
    proj = lambda la, lo: tuple(a - b for a, b in zip(_px(la, lo, z), (ox, oy)))   # noqa: E731
    return await asyncio.to_thread(_compose, got, missing, len(tiles), proj, ox, oy, width, height,
                                   tracks, markers)


def _compose(got, missing, total, proj, ox, oy, width, height, tracks, markers):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), "#e8e6e1")
    for (tx, ty), data in got:
        if not data:
            continue
        try:
            tile = Image.open(io.BytesIO(data)).convert("RGB")
            img.paste(tile, (round(tx * TILE - ox), round(ty * TILE - oy)))
        except Exception:
            pass
    img = img.convert("RGBA")
    d = ImageDraw.Draw(img)
    for t in tracks:
        xy = [proj(la, lo) for la, lo in t["points"]]
        col = _rgb(t.get("color"))
        if len(xy) > 1:
            d.line(xy, fill=(255, 255, 255), width=7, joint="curve")
            d.line(xy, fill=col, width=4, joint="curve")
        if xy:
            x, y = xy[0]
            d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 255, 255), outline=col, width=3)
    labels = []
    for m in markers:
        x, y = proj(m["lat"], m["lon"])
        s = m.get("size", 8)
        col = _rgb(m.get("color"))
        shape = m.get("shape", "dot")
        if shape == "diamond":
            d.polygon([(x, y - s - 2), (x + s + 2, y), (x, y + s + 2), (x - s - 2, y)], fill=col, outline=INK)
        elif shape == "square":
            d.rectangle([x - s, y - s, x + s, y + s], fill=col, outline=INK, width=2)
        else:
            d.ellipse([x - s - 3, y - s - 3, x + s + 3, y + s + 3], fill=(255, 255, 255))
            d.ellipse([x - s, y - s, x + s, y + s], fill=col)
        if m.get("label"):
            labels.append((x, y, s, safe_text(m["label"]), m.get("bold")))
    for x, y, s, text, bold in labels:   # sopra a tutto, con il bordo bianco per leggerle sulla mappa
        f = font(17 if bold else 15)
        w = _text_w(d, text, f)
        tx = x + s + 6 if x + s + 6 + w <= width - 6 else max(4, x - s - 6 - w)   # vicino al bordo: a sinistra
        ty = min(max(4, y - 10), height - 46)
        d.text((tx, ty), text, fill=INK, font=f, stroke_width=3, stroke_fill=(255, 255, 255))
    note = "© OpenStreetMap contributors" if has_full_font() else "(c) OpenStreetMap contributors"
    if missing:
        note = (f"{missing} tessere su {total} non disponibili · " if missing < total else "mappa non disponibile · ") + note
    f = font(13)
    w = _text_w(d, note, f)
    d.rectangle([width - w - 14, height - 22, width, height], fill=(255, 255, 255, 210))
    d.text((width - w - 7, height - 20), note, fill=INK, font=f)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85, optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- grafici nel tempo
# Colori delle serie (sempre nello stesso ordine) e inchiostri per testi e griglia: i testi
# non prendono mai il colore della serie, che resta sul segno accanto.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2", "#ee7fac"]
TEXT2 = "#666666"
GRID = "#e6e6e6"
BASE = "#bdbdbd"
CRIT = "#dc3c3d"
FUTURE = "#f4f6f9"
GAP_MIN_S = 3 * 3600


def fmt_num(v, dec=1):
    """Numero all'italiana: 3,92 · 1.250."""
    if v is None:
        return "—"
    s = f"{v:,.{dec}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def _nice_step(span, n=4):
    raw = span / max(1, n)
    p = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for f in (1, 2, 2.5, 5, 10):
        if raw <= f * p:
            return f * p
    return 10 * p


def _y_range(values, threshold=None, ymin=None, ymax=None, zero=False):
    vs = [v for v in values if v is not None] + ([threshold] if threshold is not None else [])
    if not vs:
        return 0, 1, 0.25
    lo, hi = min(vs), max(vs)
    if zero:
        lo = min(0, lo)
    if ymin is not None:
        lo = min(lo, ymin)
    if ymax is not None:
        hi = max(hi, ymax)
    if hi - lo < 1e-9:
        pad = abs(hi) * 0.05 or 1
        lo, hi = lo - pad, hi + pad
    step = _nice_step(hi - lo)
    lo2 = math.floor(lo / step) * step
    hi2 = math.ceil(hi / step) * step
    if zero and lo >= 0:
        lo2 = 0
    return lo2, hi2, step


def _segments(points, gap_s):
    """La linea si interrompe dove mancano i dati (ripetitore muto, programma fermo)."""
    seg, out = [], []
    for p in points:
        if seg and p[0] - seg[-1][0] > gap_s:
            out.append(seg)
            seg = []
        seg.append(p)
    if seg:
        out.append(seg)
    return out


def _gap_for(points):
    dts = sorted(b[0] - a[0] for a, b in zip(points, points[1:]) if b[0] > a[0])
    if not dts:
        return GAP_MIN_S
    return max(GAP_MIN_S, dts[len(dts) // 2] * 3)


def _x_ticks(t0, t1):
    """Tacche dell'asse del tempo: ore entro due giorni, poi giorni."""
    from datetime import datetime, timedelta
    span = t1 - t0
    out = []
    if span <= 2.5 * 86400:
        step_h = 3 if span <= 26 * 3600 else 6
        d = datetime.fromtimestamp(t0).replace(minute=0, second=0, microsecond=0)
        d += timedelta(hours=(step_h - d.hour % step_h) % step_h)
        while d.timestamp() <= t1:
            out.append((d.timestamp(), d.strftime("%d/%m") if d.hour == 0 else d.strftime("%H:%M"), d.hour == 0))
            d += timedelta(hours=step_h)
    else:
        days = span / 86400
        step_d = 1 if days <= 9 else 2 if days <= 16 else 5 if days <= 45 else 10
        d = datetime.fromtimestamp(t0).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        while d.timestamp() <= t1:
            if (d.toordinal() % step_d) == 0:
                out.append((d.timestamp(), d.strftime("%d/%m"), True))
            d += timedelta(days=1)
    return out


def time_chart(title, panels, t0, t1, subtitle="", now=None, width=1200):
    """PNG con uno o più pannelli che condividono l'asse del tempo (mai due scale nello
    stesso pannello: grandezze diverse vanno in pannelli diversi). Ritorna None senza Pillow.
    panels: [{title, unit?, dec?, zero?, ymin?, ymax?, threshold?: (valore, testo), note?,
              series: [{name, color?, points: [(ts, valore)], kind?: 'line'|'bar', step?, dashed?}]}]
    now: se t1 è nel futuro (previsioni), la parte dopo "adesso" è ombreggiata."""
    if not available():
        return None
    from PIL import Image, ImageDraw
    head_h = 92 if subtitle else 64
    ph, gap, foot = 230, 26, 44
    height = head_h + len(panels) * (ph + gap) + foot
    img = Image.new("RGB", (width, height), "#ffffff")
    d = ImageDraw.Draw(img)
    pad_l, pad_r = 86, 30
    d.text((pad_l - 60, 18), safe_text(title), fill=INK, font=font(30))
    if subtitle:
        d.text((pad_l - 60, 58), safe_text(subtitle), fill=TEXT2, font=font(19))
    t1 = max(t1, t0 + 60)
    pw = width - pad_l - pad_r
    X = lambda t: pad_l + (t - t0) / (t1 - t0) * pw   # noqa: E731
    ticks = _x_ticks(t0, t1)
    y = head_h
    for p in panels:
        series = [s for s in p.get("series", []) if s.get("points")]
        top = y + 44                 # spazio per il titolo del pannello e la legenda
        bottom = y + ph - 4
        plot_h = bottom - top
        ptitle = safe_text(p["title"] + (f" ({p['unit']})" if p.get("unit") else ""))
        d.text((pad_l - 60, y + 4), ptitle, fill=INK, font=font(22))
        if p.get("note"):
            f = font(19)
            note = safe_text(p["note"])
            d.text((width - pad_r - _text_w(d, note, f), y + 7), note, fill=TEXT2, font=f)
        # legenda (con almeno due serie): segno colorato e nome in inchiostro
        if len(series) >= 2:
            lx = pad_l - 60 + _text_w(d, ptitle, font(22)) + 28
            for i, s in enumerate(series):
                col = _rgb(s.get("color") or SERIES[i % len(SERIES)])
                if s.get("dashed"):
                    for k in range(3):
                        d.line([(lx + k * 8, y + 19), (lx + k * 8 + 4, y + 19)], fill=col, width=4)
                elif s.get("kind") == "bar":
                    d.rectangle([lx, y + 12, lx + 16, y + 26], fill=col)
                else:
                    d.line([(lx, y + 19), (lx + 20, y + 19)], fill=col, width=4)
                name = safe_text(s["name"])
                d.text((lx + 26, y + 8), name, fill=TEXT2, font=font(18))
                lx += 26 + _text_w(d, name, font(18)) + 24
        if now is not None and now < t1:
            d.rectangle([X(max(now, t0)), top, width - pad_r, bottom], fill=_rgb(FUTURE))
        vals = [v for s in series for _, v in s["points"]]
        thr = p.get("threshold")
        lo, hi, step = _y_range(vals, thr[0] if thr else None, p.get("ymin"), p.get("ymax"),
                                zero=p.get("zero") or any(s.get("kind") == "bar" for s in series))
        if p.get("int") and step < 1:   # conteggi: solo numeri interi sull'asse
            step, hi = 1, max(1, math.ceil(hi))
        Y = lambda v: bottom - (v - lo) / (hi - lo) * plot_h   # noqa: E731
        g = f"{step:g}"
        dec_ax = len(g.split(".")[1]) if "." in g and "e" not in g else 0
        f_ax = font(17)
        v = lo
        while v <= hi + step / 1000:
            yy = Y(v)
            d.line([(pad_l, yy), (width - pad_r, yy)], fill=_rgb(BASE if abs(v - lo) < 1e-9 else GRID), width=1)
            lab = fmt_num(v, dec_ax)
            d.text((pad_l - 10 - _text_w(d, lab, f_ax), yy - 10), lab, fill=TEXT2, font=f_ax)
            v += step
        for tx, _lab, strong in ticks:
            d.line([(X(tx), top), (X(tx), bottom)], fill=_rgb(GRID if not strong else "#d6d6d6"), width=1)
        if not series:
            msg = safe_text(p.get("empty") or "Nessun dato nel periodo")
            f = font(20)
            d.text(((pad_l + width - pad_r - _text_w(d, msg, f)) / 2, (top + bottom) / 2 - 12), msg, fill=TEXT2, font=f)
        for i, s in enumerate(series):
            col = _rgb(s.get("color") or SERIES[i % len(SERIES)])
            pts = sorted(s["points"])
            if s.get("kind") == "bar":
                # colonne affiancate: frac = parte della colonna occupata, offset = da dove parte
                stp = s.get("step") or 3600
                frac, off = s.get("frac", 1.0), s.get("offset", 0.0)
                base = Y(max(lo, 0))
                for t, val in pts:
                    if val is None:
                        continue
                    xa = X(t + stp * off) + 1.5
                    xb = X(t + stp * (off + frac)) - 1.5
                    xa, xb = max(xa, pad_l + 1), min(xb, width - pad_r)   # niente fuori dall'area
                    yt = Y(val)
                    if xb - xa >= 1.5 and abs(base - yt) >= 1:
                        r = min(4, (xb - xa) / 2, abs(base - yt) / 2)
                        d.rounded_rectangle([xa, min(yt, base), xb, max(yt, base)], radius=r, fill=col)
                continue
            gap_s = s.get("gap_s") or _gap_for(pts)
            for seg in _segments([q for q in pts if q[1] is not None], gap_s):
                xy = [(X(t), Y(val)) for t, val in seg]
                if len(xy) == 1:
                    x0, y0 = xy[0]
                    d.ellipse([x0 - 4, y0 - 4, x0 + 4, y0 + 4], fill=col)
                elif s.get("dashed"):
                    for (xa, ya), (xb, yb) in zip(xy, xy[1:]):
                        n = max(1, int(math.hypot(xb - xa, yb - ya) / 12))
                        for k in range(n):
                            fa, fb = k / n, (k + 0.55) / n
                            d.line([(xa + (xb - xa) * fa, ya + (yb - ya) * fa),
                                    (xa + (xb - xa) * fb, ya + (yb - ya) * fb)], fill=col, width=3)
                    for x0, y0 in xy:
                        d.ellipse([x0 - 5, y0 - 5, x0 + 5, y0 + 5], fill=(255, 255, 255), outline=col, width=3)
                else:
                    d.line(xy, fill=col, width=3, joint="curve")
            if s.get("mark_last") and pts:
                x0, y0 = X(pts[-1][0]), Y(pts[-1][1])
                d.ellipse([x0 - 6, y0 - 6, x0 + 6, y0 + 6], fill=col, outline=(255, 255, 255), width=2)
        if thr:
            yy = Y(thr[0])
            x = pad_l
            while x < width - pad_r:
                d.line([(x, yy), (min(x + 10, width - pad_r), yy)], fill=_rgb(CRIT), width=2)
                x += 18
            lab = safe_text(thr[1])
            f = font(17)
            d.text((width - pad_r - _text_w(d, lab, f) - 4, yy - 24 if yy - 24 > top else yy + 4), lab,
                   fill=_rgb(CRIT), font=f, stroke_width=3, stroke_fill=(255, 255, 255))
        if now is not None and t0 < now < t1:
            xn = X(now)
            d.line([(xn, top), (xn, bottom)], fill=_rgb(TEXT2), width=2)
            lab = "adesso"
            d.text((xn - _text_w(d, lab, font(16)) / 2, top - 20), lab, fill=TEXT2, font=font(16))
        y += ph + gap
    # asse del tempo sotto l'ultimo pannello
    f = font(17)
    last = None
    for tx, lab, strong in ticks:
        x = X(tx)
        w = _text_w(d, lab, f)
        if last is not None and x - w / 2 < last + 8:
            continue
        d.text((x - w / 2, y - gap + 2), lab, fill=INK if strong else TEXT2, font=f)
        last = x + w / 2
    from datetime import datetime
    stamp = safe_text(f"MeshWatch · {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    d.text((width - pad_r - _text_w(d, stamp, font(15)), height - 24), stamp, fill=TEXT2, font=font(15))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
