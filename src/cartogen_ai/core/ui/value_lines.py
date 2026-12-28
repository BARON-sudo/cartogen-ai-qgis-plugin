"""The line a confirmed get_attributes(first=N) shows in the chat. Pure.

Second Haiku run, 2026-12-28 (C51A): after "Send to cloud once" the chat said only "feature count: 40", so the values the person asked for never showed.
The confirm button runs the tool directly with no model turn (chat_tab_widget._resolve_pending_confirmation), so this line is the answer."""

LIMIT = 1500


def features_line(result, parts):
    """`parts` (what chat_formatting.summarize_tool_result already has) plus one numbered entry per feature, then the egress note."""
    rows = [", ".join(f"{key}={value}" for key, value in row.items()) for row in result.get("features", []) if isinstance(row, dict)]
    text = "; ".join([*parts, f"{len(rows)} of {result.get('feature_count', len(rows))} features: " + " | ".join(f"({i}) {r}" for i, r in enumerate(rows, 1))]
                     + ([str(result["egress_override_note"])] if result.get("egress_override_note") else []))
    return text if len(text) <= LIMIT else text[:LIMIT].rstrip() + " ..."
