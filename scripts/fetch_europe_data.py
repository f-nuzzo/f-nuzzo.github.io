"""Europe Dashboard data: ECB Data Portal (no key). Writes data/europe.json."""
import csv, http.client, io, json, sys, time, urllib.error, urllib.request
from datetime import date, timedelta
API = "https://data-api.ecb.europa.eu/service/data/{}?format=csvdata&startPeriod={}"
START = (date.today() - timedelta(days=365*11)).isoformat()

RETRY_UNTIL = time.time() + 12 * 60  # after this, one attempt per request
MAX_STALE_DAYS = 7

def fetch(url, waits=(10, 30)):
    """Read a URL, retrying when the server is slow or temporarily down."""
    for wait in (*waits, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "curl/8.7.1"}), timeout=45) as r:
                return r.read().decode()
        except (OSError, http.client.HTTPException) as e:  # timeouts, dropped connections, HTTP errors
            permanent = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
            if wait is None or permanent or time.time() > RETRY_UNTIL: raise
            print(f"retry in {wait}s: {e} {url}", flush=True)
            time.sleep(wait)

def get_many(key, column, start=START):
    """One request for several series, split by the given column."""
    flow, rest = key.split("/", 1)
    url = API.format(f"{flow}/{rest}", start)
    rows = list(csv.DictReader(io.StringIO(fetch(url))))
    out = {}
    for x in rows:
        if x["OBS_VALUE"] not in ("", "NaN"):
            out.setdefault(x[column], []).append((x["TIME_PERIOD"], float(x["OBS_VALUE"])))
    return out

def get(key):
    (obs,) = get_many(key, "KEY").values()
    return obs

def weekly(obs):  # daily -> last obs per ISO week
    out = {}
    for d, v in obs:
        y, w, _ = date.fromisoformat(d).isocalendar(); out[(y, w)] = (d, v)
    return list(out.values())

S = {
 "dfr":   ("ECB deposit rate", "%", "FM/D.U2.EUR.4F.KR.DFR.LEV", True),
 "unemp": ("Euro-area unemployment", "%", "LFSI/M.I9.S.UNEHRT.TOTAL0.15_74.T", False),
 "eurusd":("EUR/USD", "USD", "EXR/D.USD.EUR.SP00.A", True),
}
ESTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?unit=RCH_A&coicop18={}&geo={}&sinceTimePeriod={}"
def hicp(coicop, geo="EA"):
    """Eurostat HICP (ECOICOP ver.2 dataset, live since Jan 2026), annual rate of change."""
    url = ESTAT.format(coicop, geo, START[:7])
    d = json.loads(fetch(url))
    t = {i: k for k, i in d["dimension"]["time"]["category"]["index"].items()}
    return [(t[int(i)], v) for i, v in sorted(d["value"].items(), key=lambda x: int(x[0]))]

LT = {"DE":"Germany","IT":"Italy","FR":"France","ES":"Spain","GR":"Greece","NL":"Netherlands","PT":"Portugal"}
old = json.load(open("data/europe.json"))
failed = []
def safe(label, load, previous):
    """Fresh data if the source answers, otherwise the last published version."""
    try:
        return load()
    except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError) as e:
        failed.append(label); print(f"FAILED {label}, keeping previous data: {e!r}", flush=True)
        return previous

out = {"updated": date.today().isoformat(), "series": {}, "yields": {}, "curve": {}}
for k, (name, unit, key, daily) in S.items():
    obs = safe(k, lambda: weekly(get(key)) if daily else get(key), old["series"][k]["obs"])
    out["series"][k] = {"name": name, "unit": unit, "obs": obs}
    print(k, obs[-1])
for k, name, unit, coicop in [("hicp", "Euro-area inflation", "% y/y", "TOTAL"), ("core", "Core inflation", "% y/y", "TOT_X_NRG_FOOD")]:
    out["series"][k] = {"name": name, "unit": unit, "obs": safe(k, lambda: hicp(coicop), old["series"][k]["obs"])}
out["inflation_by_country"] = {c: safe(f"hicp {c}", lambda: hicp("TOTAL", {"GR": "EL"}.get(c, c))[-1], old["inflation_by_country"][c]) for c in LT}
print("hicp", out["series"]["hicp"]["obs"][-1], out["inflation_by_country"])

def load_yields():
    irs = get_many(f"IRS/M.{'+'.join(LT)}.L.L40.CI.0000.EUR.N.Z", "REF_AREA")
    return {c: {"name": name, "obs": irs[c]} for c, name in LT.items()}
out["yields"] = safe("yields", load_yields, old["yields"])
print("yields", {c: y["obs"][-1] for c, y in out["yields"].items()})

MAT = ["3M","6M","1Y","2Y","3Y","5Y","7Y","10Y","15Y","20Y","30Y"]
def load_curve():
    start = (date.today() - timedelta(days=400)).isoformat()
    yc = get_many(f"YC/B.U2.EUR.4F.G_N_A.SV_C_YM.{'+'.join('SR_' + m for m in MAT)}", "DATA_TYPE_FM", start)
    return {m: yc[f"SR_{m}"] for m in MAT}
out["curve"] = safe("curve", load_curve, old["curve"])
print("curve", out["curve"]["10Y"][-1])

if failed:  # "updated" only moves forward when every source answered
    out["updated"] = old["updated"]
with open("data/europe.json", "w") as f:
    json.dump(out, f, separators=(",", ":"))
if failed and (date.today() - date.fromisoformat(old["updated"])).days > MAX_STALE_DAYS:
    sys.exit(f"Not fully updated since {old['updated']}: {failed}")
