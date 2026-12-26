"""The progress card and the Stopped card (UI-12; dock UI spec, "Progress card and Stop").

The card shows the real steps of the task plan: the plan title and "Step 3 of 4", a bar of finished steps over all steps (never an invented
percentage; no bar until the model has a plan), and one row per step with a state icon. It has no Stop button: the composer's one button is
the Stop. After a Stop the card turns into the Stopped card: "Done before you stopped" (only steps whose task says DONE), "Not done", and
Details and Resume.

The card stays in the transcript, updated in place (chat_view_presenter's tracked span), because it is a record of the turn. Its icons are
the bundled SVGs, registered as images on the transcript's document (register_icon), so no Braille or emoji glyph is drawn.
"""
from .chat_formatting import escape_plain_text

# step state -> (icon, colour token for the icon, colour token for the text, weight)
_STATE = {
    "DONE": ("tick", "success", "muted", 400),
    "IN_PROGRESS": ("spinner", "teal", "ink", 600),
    "WAITING": ("alert", "warning_text", "ink", 400),
    "TODO": ("circle", "quiet", "muted", 400),
    "FAILED": ("error", "danger", "danger", 400),
    "SKIPPED": ("dash", "quiet", "muted", 400),
}
SPINNER_FRAMES = 8


def step_state(task, stopped=False):
    """DONE, IN_PROGRESS, WAITING (a confirmation card waits for you), TODO, FAILED or SKIPPED (after Stop). Pure."""
    status = task.get("status", "TODO")
    if status == "DONE":
        return "DONE"
    if status == "FAILED":
        return "SKIPPED" if stopped and "cancel" in str(task.get("result") or "").lower() else "FAILED"
    if task.get("pending_tool") or status == "PREVIEW_READY":
        return "SKIPPED" if stopped else "WAITING"
    if stopped:
        return "SKIPPED"
    return "IN_PROGRESS" if status == "IN_PROGRESS" else "TODO"


def step_counter(tasks):
    """'Step 3 of 4' while a step runs (finished steps plus the running one), '4 of 4 done' when all are done, '' with no steps. Pure."""
    total = len(tasks)
    if not total:
        return ""
    done = sum(1 for t in tasks if t.get("status") == "DONE")
    if done == total:
        return f"{total} of {total} done"
    running = any(t.get("status") == "IN_PROGRESS" for t in tasks)
    return f"Step {min(total, done + (1 if running else 0)) or 1} of {total}"


def bar_fraction(tasks):
    """Finished steps over all steps, or None (indeterminate) when the model has no plan yet. Pure."""
    return (sum(1 for t in tasks if t.get("status") == "DONE") / len(tasks)) if tasks else None


def done_and_not_done(tasks):
    """(done descriptions, not-done descriptions) for the Stopped card: only steps whose task says DONE count as done. Pure."""
    done = [t.get("description", "") for t in tasks if t.get("status") == "DONE"]
    rest = [t.get("description", "") for t in tasks if t.get("status") != "DONE"]
    return done, rest


def resume_request(tasks):
    """The new request Resume sends: the steps that were not done. Pure."""
    _done, rest = done_and_not_done(tasks)
    if not rest:
        return ""
    return "Continue with the steps that were not done: " + "; ".join(r.rstrip(".") for r in rest if r) + "."


def announcement(plan_data):
    """What a screen reader hears when the step changes: 'Step 3 of 4: validate geometry'. Pure."""
    tasks = plan_data.get("tasks") or []
    running = next((t for t in tasks if t.get("status") == "IN_PROGRESS"), None)
    counter = step_counter(tasks)
    return f"{counter}: {running.get('description', '')}" if running and counter else counter


def _bar_html(fraction, tokens):
    if fraction is None:
        return f'<div style="color:{tokens["muted"]};font-size:8pt;margin:6px 0;">Planning the steps…</div>'
    done_pct = max(0, min(100, round(fraction * 100)))
    cells = ""
    if done_pct:
        cells += f'<td width="{done_pct}%" style="background-color:{tokens["teal"]};height:4px;"></td>'
    if done_pct < 100:
        cells += f'<td width="{100 - done_pct}%" style="background-color:{tokens["line"]};height:4px;"></td>'
    return f'<table border="0" cellspacing="0" cellpadding="0" width="100%" style="margin:8px 0;"><tr>{cells}</tr></table>'


def render_progress_html(plan_data, tokens, icon_url, stopping=False):
    """The progress card. `icon_url(name, colour)` returns an image URL registered on the transcript's document. Pure apart from that call."""
    tasks = plan_data.get("tasks") or []
    title = escape_plain_text(plan_data.get("title") or "Plan")
    counter = escape_plain_text(step_counter(tasks))
    rows = []
    for task in tasks:
        state = step_state(task)
        icon, icon_colour, text_colour, weight = _STATE[state]
        text = escape_plain_text(task.get("description", ""))
        if state == "IN_PROGRESS" and stopping:
            text += " · Stopping after this step"
        if state == "WAITING":
            text += " · waiting for you"
        rows.append(
            f'<tr><td width="20" valign="top" style="padding:3px 0;"><img src="{icon_url(icon, tokens[icon_colour])}" width="13" height="13"></td>'
            f'<td style="padding:3px 0;color:{tokens[text_colour]};font-weight:{weight};">'
            f'<a href="cartogen://task/{task.get("id", "")}" style="text-decoration:none;color:{tokens[text_colour]};">{text}</a></td></tr>')
    first = next((t for t in tasks if t.get("status") == "IN_PROGRESS"), tasks[0] if tasks else None)
    details = (f'<a href="cartogen://task/{first.get("id", "")}" style="color:{tokens["teal"]};">Details</a>&nbsp;&nbsp;&nbsp;' if first else "")
    return (
        '<table border="0" cellspacing="0" cellpadding="0" width="100%" style="margin:8px 0;"><tr>'
        f'<td width="3" style="background-color:{tokens["teal"]};"></td>'
        f'<td style="background-color:{tokens["surface"]};border:1px solid {tokens["line"]};padding:10px 11px;">'
        f'<table border="0" cellspacing="0" cellpadding="0" width="100%"><tr><td style="font-weight:600;color:{tokens["ink"]};">{title}</td>'
        f'<td align="right" style="color:{tokens["muted"]};font-size:8pt;">{counter}</td></tr></table>'
        f'{_bar_html(bar_fraction(tasks), tokens)}'
        f'<table border="0" cellspacing="0" cellpadding="0" width="100%">{"".join(rows)}</table>'
        f'<div style="margin-top:6px;font-size:8pt;">{details}'
        f'<a href="cartogen://clearplan" style="color:{tokens["muted"]};">Clear plan</a></div>'
        '</td></tr></table>'
    )


def render_stopped_html(plan_data, tokens, icon_url):
    """The Stopped card: grey edge, "Stopped", what was done before the stop and what was not, Details and Resume. Pure apart from icon_url."""
    tasks = plan_data.get("tasks") or []
    done, rest = done_and_not_done(tasks)

    def items(lines, icon, colour):
        return "".join(
            f'<tr><td width="20" valign="top" style="padding:2px 0;"><img src="{icon_url(icon, tokens[colour])}" width="13" height="13"></td>'
            f'<td style="padding:2px 0;color:{tokens["ink"]};">{escape_plain_text(line)}</td></tr>' for line in lines)

    sections = ""
    if done:
        sections += (f'<div style="color:{tokens["muted"]};font-size:8pt;margin-top:6px;">Done before you stopped</div>'
                     f'<table border="0" cellspacing="0" cellpadding="0" width="100%">{items(done, "tick", "success")}</table>')
    if rest:
        sections += (f'<div style="color:{tokens["muted"]};font-size:8pt;margin-top:6px;">Not done</div>'
                     f'<table border="0" cellspacing="0" cellpadding="0" width="100%">{items(rest, "dash", "quiet")}</table>')
    first = tasks[0] if tasks else None
    actions = (f'<a href="cartogen://task/{first.get("id", "")}" style="color:{tokens["teal"]};">Details</a>' if first else "")
    if rest:
        actions += f'&nbsp;&nbsp;&nbsp;<a href="cartogen://resume" style="color:{tokens["teal"]};">Resume</a>'
    return (
        '<table border="0" cellspacing="0" cellpadding="0" width="100%" style="margin:8px 0;"><tr>'
        f'<td width="3" style="background-color:{tokens["quiet"]};"></td>'
        f'<td style="background-color:{tokens["surface"]};border:1px solid {tokens["line"]};padding:10px 11px;">'
        f'<div style="font-weight:600;color:{tokens["ink"]};">Stopped</div>{sections}'
        f'<div style="margin-top:8px;font-size:8pt;">{actions}</div>'
        '</td></tr></table>'
    )


def register_icon(document, name, colour, size=13, rotation=0):
    """Adds the bundled SVG icon `name` in `colour` (turned by `rotation` degrees, for the spinner) to a QTextDocument's resources and returns
    its URL for an <img src>. Rendered at twice the size so it stays sharp at 200 % scaling. Needs Qt."""
    from qgis.PyQt.QtCore import QByteArray, QRectF, Qt, QUrl
    from qgis.PyQt.QtGui import QImage, QPainter, QTextDocument
    from qgis.PyQt.QtSvg import QSvgRenderer

    from .icons import icon_svg
    url = f"cartogen-icon://{name}/{colour.lstrip('#')}/{int(rotation) % 360}"
    if document.resource(QTextDocument.ResourceType.ImageResource.value, QUrl(url)):
        return url
    pixels = size * 2
    image = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if rotation:
        painter.translate(pixels / 2, pixels / 2)
        painter.rotate(rotation)
        painter.translate(-pixels / 2, -pixels / 2)
    QSvgRenderer(QByteArray(icon_svg(name, colour).encode("utf-8"))).render(painter, QRectF(0, 0, pixels, pixels))
    painter.end()
    image.setDevicePixelRatio(2.0)
    document.addResource(QTextDocument.ResourceType.ImageResource.value, QUrl(url), image)
    return url
