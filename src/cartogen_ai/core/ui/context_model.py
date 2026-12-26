"""The context row's pure logic (UI-15): qualifiers for repeated layer names and the row's summary text. No Qt; unit tested offline."""


def layer_qualifiers(layers):
    """{layer_id: qualifier} for every layer whose name is shared with another one, '' for unique names. Each layer is a dict with id, name and
    optionally group, file and provider. The first of group, file, provider that tells the duplicates apart is used. Pure."""
    by_name = {}
    for layer in layers:
        by_name.setdefault(layer.get("name"), []).append(layer)
    result = {}
    for same in by_name.values():
        if len(same) < 2:
            for layer in same:
                result[layer["id"]] = ""
            continue
        for key in ("group", "file", "provider"):
            values = [str(layer.get(key) or "") for layer in same]
            if all(values) and len(set(values)) == len(values):
                for layer, value in zip(same, values, strict=True):
                    result[layer["id"]] = value
                break
        else:
            for index, layer in enumerate(same, 1):
                parts = [str(layer.get(k)) for k in ("group", "file", "provider") if layer.get(k)]
                result[layer["id"]] = " · ".join([*parts, f"#{index}"])
    return result


def display_name(layer, qualifiers):
    """'Jordan ADM1 (Boundaries)' when the name repeats, else the name. Pure."""
    qualifier = qualifiers.get(layer["id"], "")
    return f"{layer['name']} ({qualifier})" if qualifier else layer["name"]


def chosen_layers(layers, selection):
    """The layers the next question uses: every layer when nothing was chosen yet (the picker is opt-out), else every layer not set to False.
    A layer added since the picker was used is included, as filter_layers_by_selection does. Pure."""
    if not selection:
        return list(layers)
    return [layer for layer in layers if selection.get(layer["id"], selection.get(layer["name"])) is not False]


def context_summary(layers, selection, max_names=2):
    """The row's text, per the spec's table. `layers` carry id, name and optionally protected (bool). Pure.
    - nothing in the project: 'No layers in this project'
    - nothing chosen yet: 'All layers · 6 layers'
    - a choice: 'Jordan ADM1, Roads +2 · 4 layers', with ' · 2 protected left out' when protected layers were unchecked."""
    if not layers:
        return "No layers in this project"
    count = len(layers)
    if not selection:
        return f"All layers · {count} layer" + ("" if count == 1 else "s")
    qualifiers = layer_qualifiers(layers)
    chosen = chosen_layers(layers, selection)
    if not chosen:
        text = "No layers chosen"
    else:
        names = [display_name(layer, qualifiers) for layer in chosen[:max_names]]
        more = len(chosen) - len(names)
        text = ", ".join(names) + (f" +{more}" if more > 0 else "")
        text += f" · {len(chosen)} layer" + ("" if len(chosen) == 1 else "s")
    left_out = [layer for layer in layers if layer.get("protected") and layer not in chosen]
    if left_out:
        text += f" · {len(left_out)} protected left out"
    return text


def context_description(layers, selection):
    """The accessible description and tooltip: every selected layer with its qualifier. Pure."""
    qualifiers = layer_qualifiers(layers)
    chosen = chosen_layers(layers, selection)
    if not chosen:
        return "No layers are sent with the next question."
    return "Currently: " + ", ".join(display_name(layer, qualifiers) for layer in chosen)
