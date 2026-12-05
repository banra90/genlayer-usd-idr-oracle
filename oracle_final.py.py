# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

import typing
import json
from decimal import Decimal, ROUND_HALF_UP
import genlayer as gl

API_URL = "https://open.er-api.com/v6/latest/USD"
PAIR = "USD/IDR"
ALLOWED_DENOM = (Decimal("8875"), Decimal("23000"))
DISPLAY_DENOMS = (1, 100, 1000, 10000)
HISTORY_LIMIT = 10
ERROR_EXTERNAL = "[EXTERNAL]"
ERROR_LLM = "[LLM]"
ERROR_INTERNAL = "[INTERNAL]"


def _denom_key(denom: int) -> str:
    return "%d_IDR" % denom


def _fmt(value: Decimal, places: str) -> str:
    return str(value.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _clean_numeric(text: str) -> str:
    cleaned = str(text).strip()
    changed = True
    while changed:
        changed = False
        for prefix in ("IDR", "USD", "$", "+"):
            if cleaned.upper().startswith(prefix):
                cleaned = cleaned[len(prefix):].strip()
                changed = True
    return cleaned.replace("_", "").replace(",", "").replace(" ", "")


def _canonical_rate(value: typing.Any) -> typing.Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    try:
        rate = Decimal(_clean_numeric(str(value)))
    except (ArithmeticError, ValueError):
        return None
    if not rate.is_finite():
        return None
    if rate < ALLOWED_DENOM[0] or rate > ALLOWED_DENOM[1]:
        return None
    return _fmt(rate, "0.01")


def _parse_rate_details(payload_text: str) -> typing.Optional[dict[str, str]]:
    try:
        payload = json.loads(payload_text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("result") != "success":
        return None
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        return None
    rate = _canonical_rate(rates.get("IDR"))
    if rate is None:
        return None
    return {"rate": rate, "source_time": str(payload.get("time_last_update_utc", ""))}


def _render_note(rate: str, move_note: str, source_time: str) -> str:
    note = "USD/IDR at %s" % rate
    if move_note:
        note += ", " + move_note
    if source_time:
        note += " (source updated %s)" % source_time
    return note


class IndonesianFxOracle(gl.contract.Contract):
    last_rate: str
    last_updated: str
    last_status: str
    last_error: str
    last_source_time: str
    update_count: gl.u32
    history: str

    def __init__(self) -> None:
        self.last_rate = ""
        self.last_updated = ""
        self.last_status = "ok"
        self.last_error = ""
        self.last_source_time = ""
        self.update_count = gl.u32(0)
        self.history = ""

    def _record_error(self, message: str) -> None:
        self.last_status = "error"
        self.last_error = message
        self.last_updated = gl.message.datetime

    def _push_history(self, rate: str, note: str) -> None:
        entry = json.dumps({"rate": rate, "note": note}, sort_keys=True)
        self.history = (self.history + "|" + entry) if self.history else entry

    def _published(self, rate: str) -> dict[str, str]:
        per_usd = Decimal(rate)
        return {
            _denom_key(d): _fmt(Decimal(d) / per_usd, "0.00000001")
            for d in DISPLAY_DENOMS
        }

    @gl.public.write
    def update_rate(self) -> typing.Any:
        seed = self.last_rate

        def fetch_and_extract() -> dict[str, str]:
            response = gl.nondet.web.get(API_URL)
            if response.status != 200:
                raise gl.vm.UserError(ERROR_EXTERNAL + " source returned HTTP %d" % response.status)
            body = response.body
            if not body:
                raise gl.vm.UserError(ERROR_EXTERNAL + " source returned an empty body")
            payload_text = body.decode("utf-8")
            details = _parse_rate_details(payload_text)
            if details is None:
                raise gl.vm.UserError(ERROR_EXTERNAL + " payload was not a usable USD/IDR reading")
            rate = details["rate"]
            rates = json.loads(payload_text)["rates"]
            manifest = {"%d_IDR" % d: str(Decimal(rate) * d) for d in DISPLAY_DENOMS}
            move_note = ""
            if seed:
                delta = (Decimal(rate) / Decimal(seed) - 1) * 100
                move_note = "%s%% versus the last accepted %s" % (_fmt(delta, "0.01"), seed)
            prompt = f"""
You are the price-feed component of an on-chain USD/IDR exchange-rate oracle.

Source: {API_URL}
Payload (copy):
{payload_text}

Manifest, IDR per that many dollars:
{json.dumps(manifest, sort_keys=True)}

Task:
1. Read how many Indonesian rupiah ONE US dollar buys.
2. Copy that figure exactly from the manifest, rounded to 2 decimal places.
3. Write one short sentence describing this reading for a human reader.

Reply with ONE JSON object, nothing else, exactly these keys:
{{"rate": <number>, "note": <string>}}

Rules:
- "rate" is a bare number: no quotes, no thousands separators, no "IDR".
- Copy the figure; never recall a rate from memory and never round it off.
- Always use "." as the decimal point whatever the locale.
"""
            answer = gl.nondet.exec_prompt(prompt, response_format="json")
            if not isinstance(answer, dict):
                raise gl.vm.UserError(ERROR_LLM + " model returned %s, not an object" % type(answer).__name__)
            anchor = _canonical_rate(answer.get("rate"))
            if anchor is None:
                raise gl.vm.UserError(ERROR_LLM + " model rate unusable")
            if anchor != rate:
                raise gl.vm.UserError(ERROR_LLM + " model rate %s disagrees with parsed %s" % (anchor, rate))
            return {
                "rate": rate,
                "note": _render_note(rate, move_note, details["source_time"]),
                "source_time": details["source_time"],
            }

        try:
            result: dict[str, str] = gl.eq_principle.strict_eq(fetch_and_extract)
        except gl.vm.UserError as e:
            message = str(e.data) if hasattr(e, "data") else str(e)
            self._record_error(message)
            return {"status": "error", "message": message}
        except Exception as e:
            message = ERROR_INTERNAL + " " + repr(e)
            self._record_error(message)
            return {"status": "error", "message": message}

        self.last_rate = result["rate"]
        self.last_status = "ok"
        self.last_error = ""
        self.last_source_time = result["source_time"]
        self.last_updated = gl.message.datetime
        self.update_count = self.update_count + gl.u32(1)
        self._push_history(result["rate"], result["note"])
        return {"status": "ok", "rate": result["rate"], "note": result["note"]}

    @gl.public.view
    def get_rate(self) -> typing.Any:
        view = {
            "pair": PAIR,
            "ok": self.last_status == "ok" and self.update_count > 0,
            "rate": self.last_rate if self.update_count > 0 else None,
            "published": self._published(self.last_rate) if self.last_rate else {},
            "inverse_idr_to_usd": (
                _fmt(1 / Decimal(self.last_rate), "0.00000001")
                if self.last_rate
                else None
            ),
            "updated": self.last_updated,
            "source_time": self.last_source_time,
            "update_count": int(self.update_count),
        }
        if self.last_status == "error":
            view["error"] = self.last_error
        return view

    @gl.public.view
    def get_history(self) -> typing.Any:
        if not self.history:
            return []
        entries = [json.loads(entry) for entry in self.history.split("|")]
        return entries[-HISTORY_LIMIT:]

    @gl.public.view
    def get_config(self) -> typing.Any:
        return {
            "pair": PAIR,
            "source": API_URL,
            "allowed_denomination": {
                "min": str(ALLOWED_DENOM[0]),
                "max": str(ALLOWED_DENOM[1]),
            },
            "history_limit": HISTORY_LIMIT,
            "source_refresh_interval_seconds": 86400,
            "denominations": [_denom_key(d) for d in DISPLAY_DENOMS],
        }
