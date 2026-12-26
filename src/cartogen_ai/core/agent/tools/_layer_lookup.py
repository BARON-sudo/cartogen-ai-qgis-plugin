"""R10 (merged register A05, task list phase 3): find a layer by its ID or, failing that, by a name only one layer has.

What broke: about 40 tool modules each found a layer with mapLayersByName(name)[0], so when two layers shared a name (the same file loaded twice,
a result named like its input, a layer the person renamed) every tool silently used the FIRST one, which might not be the one on screen or the
one the person meant. Now an ID always wins, and a name two layers share is refused with both layers' IDs, so the model asks which one and
calls again with the ID.

Each module keeps its own small resolver and passes its own QgsProject.instance(), so the tests that stand in for a module's QgsProject keep
working. Main thread."""
from ...logger import log_event


class AmbiguousLayerNameError(LookupError):
    """Two or more layers carry the name asked for. The message lists them, with the ID to pass instead."""


def ambiguity_message(name, layers):
    """The refusal for a name several layers share. Pure apart from reading each layer's id and source type."""
    listed = []
    for layer in layers[:6]:
        try:
            kind = layer.providerType()
        except Exception as exc:
            log_event("swallowed_exception", tag="Tools", tool="ambiguity_message", error_class=type(exc).__name__, error=True)
            kind = "layer"
        listed.append(f"id {layer.id()} ({kind})")
    more = f" and {len(layers) - 6} more" if len(layers) > 6 else ""
    return (f"{len(layers)} layers are named '{name}': {', '.join(listed)}{more}. Nothing was changed. Ask the person which one they mean, "
            "then call again with that layer's id in place of the name.")


def find_layer(name, project):
    """The layer whose ID is `name`, else the one layer named `name`, else None. Raises AmbiguousLayerNameError when several layers have the name."""
    if not name:
        return None
    by_name = project.mapLayersByName(name)
    if not by_name:
        layer = project.mapLayer(str(name))
        try:
            return layer if layer is not None and layer.id() == str(name) else None
        except Exception as exc:     # not a layer object
            log_event("swallowed_exception", tag="Tools", tool="find_layer", error_class=type(exc).__name__, error=True)
            return None
    if len(by_name) > 1:
        raise AmbiguousLayerNameError(ambiguity_message(name, by_name))
    return by_name[0]
