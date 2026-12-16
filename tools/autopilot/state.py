"""Run state that survives any stop (a crash of the runner itself, a parked quota, a reboot). One JSON file, written atomically, so the next start carries on at the same row.

Pure apart from the file. The clock is injected."""
import json
import os
import time

VERSION = 1
MAX_ROW_ATTEMPTS = 3          # whole-row attempts (a fresh agent session each) before the row is recorded as SKIP with the reasons


class RunState:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        self.data = {"version": VERSION, "started": clock(), "rows": {}, "providers": {}, "parked_until": 0.0, "events": []}
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if loaded.get("version") == VERSION:
                    self.data = loaded
            except (OSError, ValueError):
                os.replace(path, path + ".unreadable")          # keep the evidence of what broke, start clean rather than crash the whole run

    # --- persistence
    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)

    def event(self, text):
        """A short human line for the report ('QGIS restarted', 'provider claude parked'). Capped so the file cannot grow without end."""
        self.data["events"].append({"at": round(self.clock(), 1), "text": text})
        self.data["events"] = self.data["events"][-500:]

    # --- rows
    def row(self, row_id):
        return self.data["rows"].setdefault(row_id, {"attempts": 0, "status": "pending", "history": []})

    def attempts(self, row_id):
        return self.row(row_id)["attempts"]

    def start_attempt(self, row_id, provider):
        r = self.row(row_id)
        r["attempts"] += 1
        r["history"].append({"attempt": r["attempts"], "provider": provider, "at": round(self.clock(), 1), "outcome": "running"})
        self.save()
        return r["attempts"]

    def end_attempt(self, row_id, outcome, kind="", detail=""):
        r = self.row(row_id)
        if r["history"]:
            r["history"][-1].update({"outcome": outcome, "kind": kind, "detail": detail[:300], "ended": round(self.clock(), 1)})
        self.save()

    def mark(self, row_id, status):
        self.row(row_id)["status"] = status
        self.save()

    def is_closed(self, row_id):
        return self.row(row_id)["status"] in ("done", "skipped")

    def row_exhausted(self, row_id):
        """Row attempts that were the ROW's fault count; a provider outage or quota does not (see failures.PROVIDER_KINDS)."""
        own = [h for h in self.row(row_id)["history"] if h.get("outcome") == "failed" and h.get("kind") not in _PROVIDER]
        return len(own) >= MAX_ROW_ATTEMPTS

    # --- providers (a small circuit breaker)
    def provider(self, name):
        return self.data["providers"].setdefault(name, {"failures": 0, "disabled_until": 0.0, "reason": ""})

    def provider_ok(self, name):
        p = self.provider(name)
        p["failures"] = 0
        self.save()

    def provider_down(self, name, seconds, reason):
        p = self.provider(name)
        p["failures"] += 1
        p["disabled_until"] = self.clock() + seconds
        p["reason"] = reason
        self.event(f"provider {name} unavailable for {int(seconds)} s: {reason}")
        self.save()

    def available(self, chain):
        """Providers of the chain that are not in their cooldown, in order. Pure."""
        now = self.clock()
        return [n for n in chain if self.provider(n)["disabled_until"] <= now]

    def next_available_in(self, chain):
        """Seconds until the earliest provider of the chain is usable again (0 when one is usable now)."""
        now = self.clock()
        waits = [max(0.0, self.provider(n)["disabled_until"] - now) for n in chain]
        return min(waits) if waits else 0.0

    def park(self, seconds, reason):
        self.data["parked_until"] = self.clock() + seconds
        self.event(f"run parked for {int(seconds)} s: {reason}")
        self.save()


_PROVIDER = frozenset({"usage_limit", "rate_limit", "outage", "auth", "bad_request"})


def next_row(cards, finished, state):
    """The first card the agent should do: runnable, no result line yet (`finished` is the set of ids with a final result), and not closed in the state. Pure."""
    for card in cards:
        if card.get("can_run") and card["id"] not in finished and not state.is_closed(card["id"]):
            return card
    return None
