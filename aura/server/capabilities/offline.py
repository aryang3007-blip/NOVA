"""Offline deterministic tools: random, base conversion, health math,
factorization, quadratics, matrices. Pure stdlib, no network, no LLM."""

import math
import secrets
import string

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731


# ── random ────────────────────────────────────────────────────────────

def rnumber(params):
    try:
        lo = int(params.get("min", 1))
        hi = int(params.get("max", 100))
        n = int(params.get("count", 1))
    except (TypeError, ValueError):
        return FAIL("bad_value", "min/max/count must be whole numbers.")
    if abs(lo) > 10 ** 12 or abs(hi) > 10 ** 12:
        return FAIL("bad_value", "Range is capped at ±1,000,000,000,000.")
    if lo > hi:
        lo, hi = hi, lo
    n = max(1, min(20, n))
    span = hi - lo + 1
    picks = [lo + secrets.randbelow(span) for _ in range(n)]
    s = ", ".join("**%d**" % v for v in picks)
    return {"ok": True, "data": {"picks": picks},
            "markdown": "🎲 %s  _(1–%d of %d–%d)_" % (
                s, n, lo, hi) if n > 1 else "🎲 %s" % s}


def rpick(params):
    items = params.get("items")
    if isinstance(items, str):
        items = [i.strip() for i in items.split(",")]
    if not isinstance(items, list) or not items:
        return FAIL("bad_value", "Give me a list to pick from.")
    items = [str(i).strip() for i in items if str(i).strip()][:50]
    if not items:
        return FAIL("bad_value", "Give me a list to pick from.")
    try:
        n = max(1, min(len(items), int(params.get("count", 1))))
    except (TypeError, ValueError):
        n = 1
    pool = list(items)
    picks = []
    for _ in range(n):
        picks.append(pool.pop(secrets.randbelow(len(pool))))
    s = ", ".join("**%s**" % p for p in picks)
    return {"ok": True, "data": {"picks": picks},
            "markdown": "🎯 %s" % s}


def rpassword(params):
    try:
        n = int(params.get("length", 20))
    except (TypeError, ValueError):
        return FAIL("bad_value", "Length must be a number.")
    n = max(8, min(128, n))
    alpha = string.ascii_letters + string.digits
    if str(params.get("symbols", "yes")).lower() not in ("no", "false", "0"):
        alpha += "!@#$%^&*-_=+"
    pw = "".join(secrets.choice(alpha) for _ in range(n))
    return {"ok": True, "data": {"length": n},
            "markdown": "🔑 `%s`\n\n_Generated locally with a secure random source — never sent or logged._" % pw}


# ── number bases ("255 to hex") — the one conversion family the JS ──
# ── MATH route doesn't cover (it needs value+from+to units).        ──

_BASES = {"bin": 2, "binary": 2, "oct": 8, "octal": 8, "dec": 10,
          "decimal": 10, "hex": 16, "hexadecimal": 16}
_BASE_FMT = {2: bin, 8: oct, 10: str, 16: hex}


def base_convert(params):
    raw = str(params.get("value", "")).strip().lower().replace(" ", "")
    to = _BASES.get(str(params.get("to", "")).strip().lower())
    if to is None:
        return FAIL("bad_value", "Convert to what? hex, binary, octal or decimal.")
    frm = str(params.get("from", "")).strip().lower()
    base = _BASES.get(frm)
    digits = raw
    if base is None:  # autodetect
        if raw.startswith("0x"):
            base, digits = 16, raw[2:]
        elif raw.startswith("0b"):
            base, digits = 2, raw[2:]
        elif raw.startswith("0o"):
            base, digits = 8, raw[2:]
        else:
            base = 10
    try:
        v = int(digits, base)
    except ValueError:
        return FAIL("bad_value", "“%s” isn't base-%d." % (
            params.get("value"), base))
    if v.bit_length() > 1024:
        return FAIL("bad_value", "Number too large (1024-bit cap).")
    out = _BASE_FMT[to](v)
    names = {2: "binary", 8: "octal", 10: "decimal", 16: "hex"}
    return {"ok": True, "data": {"value": v, "result": out},
            "markdown": "🔢 `%s` (base %d) = **%s** (%s)" % (
                params.get("value"), base, out, names[to])}


# ── health math (informational, never a diagnosis) ────────────────────

_DISCLAIM = "_Informational only — not medical advice._"


def bmi(params):
    try:
        kg = float(params.get("weight_kg"))
        cm = float(params.get("height_cm"))
    except (TypeError, ValueError):
        return FAIL("need_values",
                    "I need weight (kg) and height (cm): “BMI for 70 kg, 175 cm”.")
    if not (20 <= kg <= 400 and 50 <= cm <= 280):
        return FAIL("bad_value", "Those numbers look off — weight 20–400 kg, height 50–280 cm.")
    v = kg / (cm / 100) ** 2
    cat = ("underweight" if v < 18.5 else "healthy" if v < 25 else
           "overweight" if v < 30 else "obese")
    return {"ok": True, "data": {"bmi": round(v, 1), "category": cat},
            "markdown": "⚖️ BMI **%.1f** (%s).\n\n%s" % (v, cat, _DISCLAIM)}


def bmr(params):
    try:
        kg = float(params.get("weight_kg"))
        cm = float(params.get("height_cm"))
        age = int(params.get("age"))
    except (TypeError, ValueError):
        return FAIL("need_values",
                    "I need weight (kg), height (cm), age and sex: “BMR for 70 kg, 175 cm, 30, male”.")
    sex = str(params.get("sex", "")).strip().lower()
    if sex not in ("male", "female", "m", "f"):
        return FAIL("need_values", "Which sex (male/female)? It changes the formula.")
    if not (20 <= kg <= 400 and 50 <= cm <= 280 and 5 <= age <= 120):
        return FAIL("bad_value", "Those numbers look off.")
    v = 10 * kg + 6.25 * cm - 5 * age + (5 if sex in ("male", "m") else -161)
    return {"ok": True, "data": {"bmr": round(v)},
            "markdown": "🔥 BMR ≈ **%d kcal/day** (Mifflin-St Jeor, at rest).\n\n%s" % (
                round(v), _DISCLAIM)}


# ── math extensions ───────────────────────────────────────────────────

def factor(params):
    try:
        n = int(params.get("n"))
    except (TypeError, ValueError):
        return FAIL("bad_value", "Factor what? “Factor 360”.")
    if abs(n) > 10 ** 12:
        return FAIL("bad_value", "Capped at ±1,000,000,000,000.")
    if n in (0, 1, -1):
        return {"ok": True, "data": {"factors": [n]},
                "markdown": "🧮 %d has no prime factors." % n}
    rest, out, d = abs(n), [], 2
    while d * d <= rest:
        while rest % d == 0:
            out.append(d)
            rest //= d
        d += 1 if d == 2 else 2
    if rest > 1:
        out.append(rest)
    if n < 0:
        out = [-1] + out
    return {"ok": True, "data": {"factors": out},
            "markdown": "🧮 %d = **%s**" % (n, " × ".join(str(f) for f in out))}


def _fmt_num(x):
    return str(int(x)) if float(x).is_integer() else "%.4g" % x


def quadratic(params):
    try:
        a = float(params.get("a"))
        b = float(params.get("b"))
        c = float(params.get("c"))
    except (TypeError, ValueError):
        return FAIL("bad_value", "Give me a, b and c: “solve x²+5x+6” → a=1, b=5, c=6.")
    if a == 0:
        if b == 0:
            return FAIL("bad_value", "That's not an equation in x (a and b are both 0).")
        return {"ok": True, "data": {"roots": [-c / b]},
                "markdown": "🧮 Linear: x = **%s**" % _fmt_num(-c / b)}
    disc = b * b - 4 * a * c
    if disc >= 0:
        r1 = (-b + math.sqrt(disc)) / (2 * a)
        r2 = (-b - math.sqrt(disc)) / (2 * a)
        roots = [r1] if r1 == r2 else [r1, r2]
        md = "🧮 x = **%s**" % ", ".join(_fmt_num(r) for r in roots)
    else:
        re = -b / (2 * a)
        im = math.sqrt(-disc) / (2 * a)
        roots = [{"re": re, "im": im}, {"re": re, "im": -im}]
        md = "🧮 x = **%s ± %si**" % (_fmt_num(re), _fmt_num(im))
    return {"ok": True, "data": {"roots": roots, "discriminant": disc},
            "markdown": md}


def _as_matrix(m):
    if not isinstance(m, list) or not m or len(m) > 5:
        return None
    rows = []
    width = None
    for row in m:
        if not isinstance(row, (list, tuple)) or len(row) > 5:
            return None
        try:
            nums = [float(x) for x in row]
        except (TypeError, ValueError):
            return None
        if width is None:
            width = len(nums)
        if len(nums) != width or width == 0:
            return None
        rows.append(nums)
    return rows


def _det(m):
    n = len(m)
    if n == 1:
        return m[0][0]
    if n == 2:
        return m[0][0] * m[1][1] - m[0][1] * m[1][0]
    total = 0.0
    for j in range(n):
        minor = [r[:j] + r[j + 1:] for r in m[1:]]
        total += ((-1) ** j) * m[0][j] * _det(minor)
    return total


def _fmt_matrix(m):
    return "\n".join("[" + "  ".join("%8s" % _fmt_num(x) for x in row) + "]"
                     for row in m)


def matrix(params):
    op = str(params.get("op", "")).strip().lower()
    a = _as_matrix(params.get("a"))
    if a is None:
        return FAIL("bad_value", "Matrix A must be rows of numbers (max 5×5).")
    if op in ("add", "plus", "sum"):
        b = _as_matrix(params.get("b"))
        if b is None or len(a) != len(b) or len(a[0]) != len(b[0]):
            return FAIL("bad_value", "Addition needs two same-size matrices.")
        out = [[x + y for x, y in zip(ra, rb)] for ra, rb in zip(a, b)]
    elif op in ("mul", "multiply", "times"):
        b = _as_matrix(params.get("b"))
        if b is None or len(a[0]) != len(b):
            return FAIL("bad_value",
                        "For A×B, A's columns must equal B's rows.")
        out = [[sum(x * y for x, y in zip(ra, cb)) for cb in zip(*b)]
               for ra in a]
    elif op in ("det", "determinant"):
        if len(a) != len(a[0]):
            return FAIL("bad_value", "Determinant needs a square matrix.")
        d = _det(a)
        return {"ok": True, "data": {"det": d},
                "markdown": "🧮 det = **%s**" % _fmt_num(d)}
    else:
        return FAIL("bad_value", "Matrix op must be add, mul or det.")
    return {"ok": True, "data": {"result": out},
            "markdown": "🧮\n```\n%s\n```" % _fmt_matrix(out)}
