# Dependencies:
# - py-genlayer:kzybg95x1gn21dw72m7hyg0maaap004n4nx55j9yt6f

import typing
import json
from decimal import Decimal

import genlayer as gl

API_URL = "https://open.er-api.com/v6/latest/USD"
PAIR = "USD/IDR"
ERROR_EXTERNAL = "[EXTERNAL] "
ERROR_LLM = "[LLM] "
ERROR_INTERNAL = "[INTERNAL] "
ERROR_AUTH = "[AUTH] "
ERROR_INPUT = "[INPUT] "


class AgentOracle:
    owner: str
    last_rate: str
    last_status: str
    last_error: str
    last_updated: str
    update_count: int
    last_question: str
    last_answer: str
    last_answer_status: str
    answer_count: int
    answer_history: str
    wallet_dest: str

    def __init__(self) -> None:
        self.owner = str(gl.message.caller_address)
        self.last_rate = ""
        self.last_status = "ok"
        self.last_error = ""
        self.last_updated = ""
        self.update_count = 0
        self.last_question = ""
        self.last_answer = ""
        self.last_answer_status = "ok"
        self.answer_count = 0
        self.answer_history = ""
        self.wallet_dest = ""

    # ---------- helpers ----------

    def _record_rate_error(self, message: str) -> None:
        self.last_status = "error"
        self.last_error = message

    def _record_answer_error(self, message: str) -> None:
        self.last_answer_status = "error"
        self.last_error = message

    def _push(self, acc: str, entry: str, limit: int) -> str:
        nxt = (acc + "|" + entry) if acc else entry
        parts = nxt.split("|")
        if len(parts) > limit:
            parts = parts[-limit:]
        return "|".join(parts)

    def _require_owner(self) -> None:
        if str(gl.message.caller_address) != str(self.owner):
            raise gl.vm.UserError(ERROR_AUTH + "only the contract owner can call this method")

    # ---------- rate oracle (original behavior, kept intact) ----------

    @gl.public.write
    def update_rate(self) -> typing.Any:
        def fetch_and_extract() -> dict[str, str]:
            response = gl.nondet.web.get(API_URL)
            if response.status != 200:
                raise gl.vm.UserError(ERROR_EXTERNAL + "source returned HTTP %d" % response.status)
            body = response.body
            if not body:
                raise gl.vm.UserError(ERROR_EXTERNAL + "source returned an empty body")
            payload_text = body.decode("utf-8")
            try:
                payload = json.loads(payload_text)
                rate = str(payload["rates"]["IDR"])
            except Exception:
                raise gl.vm.UserError(ERROR_EXTERNAL + "payload was not a usable USD/IDR reading")
            if not rate.replace(".", "", 1).isdigit():
                raise gl.vm.UserError(ERROR_EXTERNAL + "parsed rate is not numeric")
            answer = gl.nondet.exec_prompt(
                "Reply with ONLY the number in this text that says how many "
                "Indonesian rupiah one US dollar buys. Text: " + rate,
            )
            if answer is None or str(answer).strip() == "":
                raise gl.vm.UserError(ERROR_LLM + "model returned nothing")
            got = str(answer).strip().replace(",", "")
            if not got.replace(".", "", 1).isdigit():
                raise gl.vm.UserError(ERROR_LLM + "model rate is not numeric")
            if abs(Decimal(got) - Decimal(rate)) > Decimal("0.01"):
                raise gl.vm.UserError(ERROR_LLM + "model rate disagrees with source")
            return {"rate": rate, "got": got}

        try:
            result: dict[str, str] = gl.eq_principle.strict_eq(fetch_and_extract)
        except gl.vm.UserError as e:
            message = str(e.data) if hasattr(e, "data") else str(e)
            self._record_rate_error(message)
            return {"status": "error", "message": message}
        except Exception as e:
            self._record_rate_error(ERROR_INTERNAL + repr(e))
            return {"status": "error", "message": ERROR_INTERNAL + repr(e)}

        self.last_rate = result["rate"]
        self.last_status = "ok"
        self.last_error = ""
        self.last_updated = gl.message.datetime
        self.update_count = self.update_count + gl.u32(1)
        return {"status": "ok", "rate": result["rate"]}

    @gl.public.view
    def get_rate(self) -> typing.Any:
        return {
            "pair": PAIR,
            "ok": self.last_status == "ok" and self.update_count > 0,
            "rate": self.last_rate if self.update_count > 0 else None,
            "updated": self.last_updated,
            "update_count": int(self.update_count),
            "error": self.last_error if self.last_status == "error" else None,
        }

    # ---------- free-form query (the claimed agent behavior) ----------

    @gl.public.write
    def submit_query(self, question: str) -> typing.Any:
        q = (question or "").strip()
        if len(q) < 3:
            self._record_answer_error(ERROR_INPUT + "question too short")
            return {"status": "error", "message": ERROR_INPUT + "question too short"}
        if len(q) > 500:
            q = q[:500]

        def ask() -> dict[str, str]:
            rate_line = ""
            if self.update_count > 0:
                rate_line = " Current stored USD/IDR rate: " + str(self.last_rate) + "."
            answer = gl.nondet.exec_prompt(
                "You are a concise on-chain oracle agent. Answer the user question "
                "in at most 60 words. Use the stored rate if the question is about "
                "USD/IDR." + rate_line + " Question: " + q,
            )
            if answer is None or str(answer).strip() == "":
                raise gl.vm.UserError(ERROR_LLM + "model returned nothing")
            return {"answer": str(answer).strip()[:600]}

        try:
            result: dict[str, str] = gl.eq_principle.strict_eq(ask)
        except gl.vm.UserError as e:
            message = str(e.data) if hasattr(e, "data") else str(e)
            self._record_answer_error(message)
            return {"status": "error", "message": message}
        except Exception as e:
            self._record_answer_error(ERROR_INTERNAL + repr(e))
            return {"status": "error", "message": ERROR_INTERNAL + repr(e)}

        self.last_question = q
        self.last_answer = result["answer"]
        self.last_answer_status = "ok"
        self.answer_count = self.answer_count + gl.u32(1)
        self.answer_history = self._push(
            self.answer_history,
            json.dumps({"q": q[:120], "a": result["answer"][:200]}, sort_keys=True),
            10,
        )
        return {"status": "ok", "answer": result["answer"]}

    @gl.public.view
    def get_last_answer(self) -> typing.Any:
        return {
            "ok": self.last_answer_status == "ok" and self.answer_count > 0,
            "question": self.last_question,
            "answer": self.last_answer if self.answer_count > 0 else None,
            "answer_count": int(self.answer_count),
            "history": self.answer_history,
            "error": self.last_error if self.last_answer_status == "error" else None,
        }

    # ---------- wallet control (owner-gated destination management) ----------

    @gl.public.write
    def set_wallet_dest(self, destination: str) -> typing.Any:
        self._require_owner()
        d = (destination or "").strip()
        if not d.startswith("0x") or len(d) != 42:
            self._record_answer_error(ERROR_INPUT + "destination must be a 0x address")
            return {"status": "error", "message": ERROR_INPUT + "destination must be a 0x address"}
        self.wallet_dest = d
        return {"status": "ok", "wallet_dest": self.wallet_dest}

    @gl.public.view
    def get_wallet_status(self) -> typing.Any:
        return {
            "owner": self.owner,
            "caller_is_owner": str(gl.message.caller_address) == str(self.owner),
            "wallet_dest": self.wallet_dest,
        }

    @gl.public.write
    def owner_note(self, note: str) -> typing.Any:
        """Owner-gated write: proves caller-linked wallet control on-chain."""
        self._require_owner()
        n = (note or "").strip()[:200]
        self.last_error = ""
        self.answer_history = self._push(
            self.answer_history,
            json.dumps({"owner_note": n}, sort_keys=True),
            10,
        )
        return {"status": "ok", "note": n, "by_owner": True}
