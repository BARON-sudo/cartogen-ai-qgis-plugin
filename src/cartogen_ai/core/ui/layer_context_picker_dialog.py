"""Layer context picker -- Broadsheet redesign Phase 3, mockup state 1l ("Context for
this question ... Cartogen sends schema and a sample of rows -- never the whole table.
Uncheck anything sensitive."). Explicit, per-question control over which loaded layers'
schema actually reaches the model, instead of every loaded layer's schema always being
sent unconditionally.

Opt-out, not opt-in (see map_context.py's filter_layers_by_selection docstring): a user
who never opens this dialog at all sees today's unchanged behavior. Opening it once and
clicking OK commits whatever was checked at that point as the new selection, which then
applies to every send until the dialog is reopened and changed again -- it is not
re-asked on every single turn, matching the mockup's own framing ("chosen before you ask
rather than guessed", not "asked every time")."""

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox, QScrollArea, QWidget,
)

from ..agent.map_context import estimate_layer_context_tokens
from ..logger import log_event


class LayerContextPickerDialog(QDialog):
    def __init__(self, layers, selection, sensitivity_lookup=None, parent=None, qualifiers=None, sources=None):
        """`layers`: the list get_map_context_summary()["layers"] returns.
        `selection`: the CURRENT {layer_name: bool} dict (chat_tab_widget.py's
        self._layer_context_selection) -- an entry already present here wins over the
        sensitivity-based default, so re-opening the dialog doesn't forget a choice the
        user already made.
        `sensitivity_lookup`: optional callable(layer_name) -> level-or-None, used ONLY
        to pick each checkbox's INITIAL state the first time a layer is seen (never
        called again after that -- see _checkboxes' construction below). Defaults to
        agent/tools/sensitivity_tools.get_layer_sensitivity when not given.
        UI-15: a layer with an "id" is keyed by it, so two layers with one name are two rows; `qualifiers` ({id: text}) names which is which
        and `sources` ({id: path}) gives a duplicate's full source on a second line."""
        super().__init__(parent)
        self.setWindowTitle(QCoreApplication.translate("CartogenAI", "Context for this question"))
        self._layers = layers
        self._selection = dict(selection or {})
        self._sensitivity_lookup = sensitivity_lookup or self._default_sensitivity_lookup
        self._checkboxes = {}
        self._qualifiers = qualifiers or {}
        self._sources = sources or {}
        self.init_ui()

    @staticmethod
    def _default_sensitivity_lookup(layer_name, layer_id=None):
        """The layer's protection level, found by its ID when there is one. Two layers can share a name (Haiku run 2026-12-28, C53A: two
        "Jordan ADM1" layers): a lookup by name then raised AmbiguousLayerNameError, which was swallowed, so a tagged copy started ticked.
        A level that cannot be read counts as protected (DEF-8), so the layer starts unticked."""
        from ..models.sensitivity import get_layer_sensitivity as level_of
        try:
            if layer_id:
                from qgis.core import QgsProject
                layer = QgsProject.instance().mapLayer(layer_id)
                if layer is not None:
                    return level_of(layer).get("level")
            from ..agent.tools.sensitivity_tools import get_layer_sensitivity
            result = get_layer_sensitivity(layer_name)
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="_default_sensitivity_lookup", error_class=type(_exc).__name__, error=True)
            return "SENSITIVE"
        if not isinstance(result, dict) or "error" in result:
            return None
        return result.get("level")

    def init_ui(self):
        layout = QVBoxLayout(self)

        note = QLabel(
            QCoreApplication.translate("CartogenAI", "Cartogen sends each checked layer's schema and a sample of rows -- never "
            "the whole table. Uncheck anything sensitive.")
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.token_label = QLabel("")
        layout.addWidget(self.token_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        rows_widget = QWidget()
        rows_layout = QVBoxLayout(rows_widget)
        for layer in self._layers:
            name = layer.get("name", "")
            key = layer.get("id") or name
            checked = self._initial_checked_state(key, name)
            qualifier = self._qualifiers.get(key, "")
            shown = f"{name} ({qualifier})" if qualifier else name
            label = f"{shown}  ({layer.get('type', '')}, {layer.get('feature_count', '?')} features)"
            if qualifier and self._sources.get(key):
                label += "\n" + self._sources[key]
            box = QCheckBox(label)
            box.setChecked(checked)
            box.stateChanged.connect(self._update_token_label)
            rows_layout.addWidget(box)
            self._checkboxes[key] = box
        rows_layout.addStretch()
        scroll.setWidget(rows_widget)
        layout.addWidget(scroll, stretch=1)

        self._update_token_label()

        button_row = QHBoxLayout()
        ok_btn = QPushButton(QCoreApplication.translate("CartogenAI", "OK"))
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton(QCoreApplication.translate("CartogenAI", "Cancel"))
        cancel_btn.setObjectName("secondaryButton")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(cancel_btn)
        button_row.addWidget(ok_btn)
        layout.addLayout(button_row)

    def _initial_checked_state(self, key, layer_name=None):
        """An entry already in self._selection (a choice made in a PRIOR opening of this
        dialog) always wins. Otherwise: unchecked if the layer carries a real sensitivity
        classification (set_layer_sensitivity was ever called on it), checked otherwise --
        the mockup's own stated default."""
        layer_name = layer_name if layer_name is not None else key
        for k in (key, layer_name):
            if k in self._selection:
                return bool(self._selection[k])
        if self._sensitivity_lookup == self._default_sensitivity_lookup and key != layer_name:
            level = self._default_sensitivity_lookup(layer_name, key)
        else:
            level = self._sensitivity_lookup(layer_name)
        return not level

    def _update_token_label(self, *_args):
        checked_layers = [layer for layer in self._layers if self._checkboxes.get(layer.get("id") or layer.get("name")) and
                           self._checkboxes[layer.get("id") or layer.get("name")].isChecked()]
        tokens = estimate_layer_context_tokens(checked_layers)
        self.token_label.setText(f"~{tokens:,} tokens" if checked_layers else "No layers selected")

    def result_selection(self):
        """{layer_id: bool} (or {layer_name: bool} for layers given without an id) reflecting every checkbox's final state -- the caller
        (chat_tab_widget.py) replaces its own self._layer_context_selection with this
        wholesale on accept(), so a layer unchecked here stays excluded on every future
        send until this dialog is reopened and rechecked, and a layer removed from the
        project entirely simply has no matching entry to look up next time."""
        return {name: box.isChecked() for name, box in self._checkboxes.items()}
