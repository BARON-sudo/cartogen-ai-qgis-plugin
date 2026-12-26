"""What the dock header says about the provider and where your data can go (UI-04, UI-05; dock UI spec, "Header").

Pure: no Qt or QGIS import. The data-location status is computed from the same two inputs the egress gate uses (egress_gate.is_local_endpoint on
the client's endpoint, and egress_gate.read_mode), so the header cannot disagree with what the gate will do (A08, R29). An unreadable or
invalid protection setting already reads as Enforce in read_mode, so it shows as "protected layers blocked", never as "no layer protection".
"""
from ..models import egress_gate

# key -> (full text, narrow text, tone, icon, accessible description)
_STATUS = {
    "local": ("Local only", "Local", "success", "local", "Selected context stays on this device."),
    "cloud_enforce": ("Cloud · protected layers blocked", "Cloud", "neutral", "cloud",
                      "The model runs in the cloud. Layers tagged Restricted or Sensitive are never sent to it."),
    "cloud_warn": ("Cloud · asks before protected layers", "Cloud", "warning", "cloud",
                   "The model runs in the cloud. You are asked before a Restricted or Sensitive layer, or a layer with no tag, is sent."),
    "cloud_off": ("Cloud · no layer protection", "Cloud", "danger", "cloud",
                  "The model runs in the cloud and layer protection is off: any layer it reads can be sent."),
    "not_connected": ("Not connected", "Not connected", "neutral", "alert", "No provider is set up. Open Settings to choose one."),
}
_TONE_TOKEN = {"success": "success", "neutral": "muted", "warning": "warning_text", "danger": "danger"}


def data_location_key(provider_is_local, mode, connected=True):
    """'local', 'cloud_enforce', 'cloud_warn', 'cloud_off' or 'not_connected'. A mode that is not one of the gate's modes counts as Enforce,
    as egress_gate.read_mode treats it. Pure."""
    if not connected:
        return "not_connected"
    if provider_is_local:
        return "local"
    if mode == egress_gate.MODE_OFF:
        return "cloud_off"
    if mode == egress_gate.MODE_WARN:
        return "cloud_warn"
    return "cloud_enforce"


def data_location(provider_is_local, mode, connected=True):
    """The header status for a provider and a protection mode: {"key", "text", "short", "tone", "colour_token", "icon", "description"}.
    Colour never carries the meaning alone: every status has an icon and a word. Pure."""
    key = data_location_key(provider_is_local, mode, connected)
    text, short, tone, icon, description = _STATUS[key]
    return {"key": key, "text": text, "short": short, "tone": tone, "colour_token": _TONE_TOKEN[tone], "icon": icon, "description": description}


def status_for_endpoint(endpoint, mode, connected=True):
    """data_location() for a client endpoint, read the way the egress gate reads it. A client with no endpoint (the CLI bridges) is a cloud
    provider. Pure."""
    return data_location(egress_gate.is_local_endpoint(endpoint), mode, connected)


def provider_short_name(label):
    """'Ollama (Local)' -> 'Ollama', 'Claude / Anthropic (Hosted)' -> 'Claude / Anthropic', 'Codex CLI (experimental)' -> 'Codex CLI'. Pure."""
    text = str(label or "").strip()
    if text.endswith(")") and " (" in text:
        text = text[: text.rindex(" (")]
    return text


def provider_chip_text(label, model):
    """The provider chip: 'Ollama · llama3.1', or the provider alone when the model is not known. The provider is never cut; the widget elides
    only the model (spec, V1). Pure."""
    name = provider_short_name(label)
    model = str(model or "").strip()
    return f"{name} · {model}" if model else name


def provider_chip_parts(label, model):
    """(provider, model) as shown on the chip, so the widget can keep the provider whole and elide the model in the middle. Pure."""
    return provider_short_name(label), str(model or "").strip()


def endpoint_host(endpoint):
    """'host' or 'host:port' of an endpoint URL, '' when there is none. Never a path or query, which could hold a key. Pure."""
    from urllib.parse import urlparse
    if not isinstance(endpoint, str) or not endpoint.strip():
        return ""
    try:
        parsed = urlparse(endpoint if "://" in endpoint else "//" + endpoint)
        host = parsed.hostname or ""
        return f"{host}:{parsed.port}" if host and parsed.port else host
    except ValueError:
        return ""


def chip_tooltip(label, model, endpoint):
    """The full 'provider · model · endpoint' line for the chip's tooltip and accessible description. Pure."""
    parts = [provider_short_name(label)]
    if model:
        parts.append(str(model))
    host = endpoint_host(endpoint)
    if host:
        parts.append(host)
    return " · ".join(parts)


def provider_needs_key(provider):
    """True for a hosted provider that cannot work without a stored API key. Ollama and the CLI bridges need none. Pure."""
    from ...infrastructure.settings_keys import CLI_PROVIDERS, ROUTER_PROVIDER
    return provider not in ("ollama", ROUTER_PROVIDER) and provider not in CLI_PROVIDERS


def provider_connected(provider, has_key, agent_ready=True):
    """False when the chip should read "Choose a provider": no provider, no agent, or a hosted provider with no key. Pure."""
    if not provider or not agent_ready:
        return False
    return bool(has_key) or not provider_needs_key(provider)


def elide_middle(text, max_chars):
    """`text` cut in the middle with an ellipsis to at most `max_chars` characters (the widget uses font metrics; this is the plain-text
    fallback used in tests and tooltips). Pure."""
    text = str(text or "")
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars == 1:
        return "…"
    keep = max_chars - 1
    head = (keep + 1) // 2
    tail = keep - head
    return text[:head] + "…" + (text[-tail:] if tail else "")


def run_button_state(send_enabled, stop_enabled, stopping, has_text, ready=True):
    """What the composer's one Send/Stop button shows (UI-07): (mode, enabled, accessible name, tooltip), mode being 'send', 'stop' or
    'stopping'. `send_enabled` and `stop_enabled` are the two flags the chat code has always set on its old separate buttons. Pure."""
    if send_enabled:
        if not ready:
            return "send", False, "Send prompt", "Choose a provider in Settings first."
        if not has_text:
            return "send", False, "Send prompt", "Type a message to send."
        return "send", True, "Send prompt", "Send (Enter)"
    if stop_enabled:
        return "stop", True, "Stop task", "Stop after the current step"
    if stopping:
        return "stopping", False, "Stopping", "Stopping after the current step"
    return "send", False, "Send prompt", "Working…"
