"""Keyless JSON fetching for online capabilities. Stdlib only.

JSON_GET is the test seam: fn(url, timeout) -> (status, parsed_json).
Live failures always surface as honest NetError (never fabricated data).
"""

import json
import urllib.error
import urllib.request

UA = {"User-Agent": "AURA-assistant/1.0 (+local)"}

JSON_GET = None  # fn(url, timeout) -> (status, dict|list)


class NetError(Exception):
    pass


def _read_capped(resp, limit=1 << 20):
    chunks = []
    total = 0
    while True:
        b = resp.read(65536)
        if not b:
            break
        total += len(b)
        if total > limit:
            raise NetError("response too large")
        chunks.append(b)
    return b"".join(chunks)


def jget(url, timeout=12):
    if JSON_GET is not None:
        return JSON_GET(url, timeout)
    req = urllib.request.Request(url, headers=dict(UA))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(_read_capped(r))
    except urllib.error.HTTPError as e:
        raise NetError("HTTP %s for %s" % (e.code, url))
    except Exception as e:
        raise NetError("%s: %s" % (type(e).__name__, e))
