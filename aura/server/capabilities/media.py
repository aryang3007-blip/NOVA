"""QR codes and image helpers. Needs Pillow / qrcode (optional deps);
without them the capability says exactly how to enable itself."""

import os
import time

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731


def _outdir():
    d = os.path.join(os.path.expanduser("~"), "aura-files")
    os.makedirs(d, exist_ok=True)
    return d


def qr(params):
    text = str(params.get("text", "")).strip()
    if not text:
        return FAIL("need_text", "What should the QR code contain? “QR for https://example.com”.")
    try:
        import qrcode
    except ImportError:
        return FAIL("need_dep", "QR needs the `qrcode` package: `pip install qrcode pillow`, then restart AURA.")
    img = qrcode.make(text[:2000])
    path = os.path.join(_outdir(), "aura-qr-%d.png" % int(time.time()))
    img.save(path)
    return {"ok": True, "data": {"path": path},
            "markdown": "🔳 QR saved: `%s`" % path}


def _pil():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None


def _resolve(path):
    p = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(p):
        return None
    return p


def image_info(params):
    Image = _pil()
    if Image is None:
        return FAIL("need_dep", "Image tools need Pillow: `pip install pillow`, then restart AURA.")
    p = _resolve(params.get("path"))
    if p is None:
        return FAIL("no_file", "Can't find that image. Give me the full path.")
    try:
        with Image.open(p) as im:
            w, h = im.size
            fmt = im.format
    except Exception:
        return FAIL("no_file", "That file isn't an image I can read.")
    size = os.path.getsize(p)
    return {"ok": True, "data": {"path": p, "width": w, "height": h, "format": fmt, "bytes": size},
            "markdown": "🖼️ `%s`\n• %s, %d×%d px, %.1f KB" % (p, fmt, w, h, size / 1024)}


def image_compress(params):
    Image = _pil()
    if Image is None:
        return FAIL("need_dep", "Image tools need Pillow: `pip install pillow`, then restart AURA.")
    p = _resolve(params.get("path"))
    if p is None:
        return FAIL("no_file", "Can't find that image. Give me the full path.")
    try:
        q = max(10, min(95, int(params.get("quality", 70))))
    except (TypeError, ValueError):
        q = 70
    try:
        with Image.open(p) as im:
            out = os.path.join(_outdir(), "aura-compressed-%d.jpg" % int(time.time()))
            im.convert("RGB").save(out, "JPEG", quality=q, optimize=True)
    except Exception:
        return FAIL("no_file", "That file isn't an image I can read.")
    before, after = os.path.getsize(p), os.path.getsize(out)
    return {"ok": True, "data": {"path": out, "before": before, "after": after},
            "markdown": "🗜️ %.1f KB → %.1f KB: `%s`" % (before / 1024, after / 1024, out)}


def image_convert(params):
    Image = _pil()
    if Image is None:
        return FAIL("need_dep", "Image tools need Pillow: `pip install pillow`, then restart AURA.")
    p = _resolve(params.get("path"))
    if p is None:
        return FAIL("no_file", "Can't find that image. Give me the full path.")
    fmt = "".join(str(params.get("format", "png")).split()).lower().lstrip(".")
    if fmt in ("jpg", "jpeg"):
        fmt, mode = "jpg", "RGB"
    elif fmt == "png":
        fmt, mode = "png", None
    elif fmt == "webp":
        fmt, mode = "webp", None
    else:
        return FAIL("bad_format", "I convert to png, jpg or webp.")
    try:
        with Image.open(p) as im:
            out = os.path.join(_outdir(), "aura-converted-%d.%s" % (int(time.time()), fmt))
            (im.convert(mode) if mode else im).save(out)
    except Exception:
        return FAIL("no_file", "That file isn't an image I can read.")
    return {"ok": True, "data": {"path": out},
            "markdown": "🔄 Converted to %s: `%s`" % (fmt.upper(), out)}


def images_to_pdf(params):
    Image = _pil()
    if Image is None:
        return FAIL("need_dep", "PDF export needs Pillow: `pip install pillow`, then restart AURA.")
    paths = params.get("paths")
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not paths:
        return FAIL("no_file", "Which images? “PDF from <path1> and <path2>”.")
    imgs = []
    for raw in paths[:20]:
        p = _resolve(raw)
        if p is None:
            return FAIL("no_file", "Can't find: %s" % raw)
        try:
            imgs.append(Image.open(p).convert("RGB"))
        except Exception:
            return FAIL("no_file", "Not an image I can read: %s" % raw)
    out = os.path.join(_outdir(), "aura-images-%d.pdf" % int(time.time()))
    try:
        imgs[0].save(out, save_all=True, append_images=imgs[1:])
    finally:
        for im in imgs:
            im.close()
    return {"ok": True, "data": {"path": out, "pages": len(imgs)},
            "markdown": "📄 %d image%s → `%s`" % (len(imgs), "" if len(imgs) == 1 else "s", out)}
