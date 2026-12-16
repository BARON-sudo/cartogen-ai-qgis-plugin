"""The 'Autopilot' section appended to REPORT.md: who ran each row, how many attempts, every recovery, and the trust rule applied. Pure apart from reads."""
import collections


def section(results, state, cards):
    rows = state.data["rows"]
    kinds = collections.Counter(h.get("kind") for r in rows.values() for h in r["history"] if h.get("outcome") == "failed")
    lines = ["", "## Autopilot", "",
             "The rows above were run by tools/autopilot with no person at the PC. Trust is unchanged: a PASS counts only as VERIFIED when the watcher's window picture, layer table and (for a model row) the plugin's own tool record exist; the harness never upgrades a result.",
             "Policy (Alaa, 2026-12-16): evidence from the real-QGIS CI job counts as verified for rows that check a tool, NOT for rows about the model's choices or how a page looks; those stay agent or hand rows.", ""]
    total = sum(r["attempts"] for r in rows.values())
    lines += [f"Rows attempted: {len(rows)}; attempts: {total}; failed attempts by cause: " + (", ".join(f"{k or 'unknown'} {v}" for k, v in kinds.most_common()) or "none"), ""]
    lines += ["| row | attempts | final | providers used | failures |", "|---|---|---|---|---|"]
    for card in cards:
        r = rows.get(card["id"])
        if not r:
            continue
        provs = ", ".join(sorted({h.get("provider", "") for h in r["history"]}))
        fails = "; ".join(f"{h.get('kind')}" for h in r["history"] if h.get("outcome") == "failed") or ""
        lines.append(f"| {card['id']} | {r['attempts']} | {r['status']} | {provs} | {fails} |")
    events = state.data.get("events", [])[-40:]
    if events:
        lines += ["", "### Recoveries and provider events (last 40)", *[f"- {e['text']}" for e in events]]
    lines.append("")
    return "\n".join(lines) + "\n"
