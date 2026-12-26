"""Layer data-sensitivity classification dialog.

IMPLEMENTATION_TRACKER.md §1.4 decision 3 (who classifies layers, and how),
answered 2026-09-28: manual tagging stays the model -- no automatic prompt at
layer-load time (see that entry for why an interrupt on every load was
rejected) -- but manual tagging is no longer chat-only. Before this dialog,
the only way to call `set_layer_sensitivity` was to ask the AI to do it in
chat; there was no direct QGIS UI control at all. This dialog is that
control, opened from the dock's header button (dock_widget.py), the same
"small standalone dialog" pattern settings_dialog.py/memory_dialog.py
already established.

Calls `agent/tools/sensitivity_tools.py`'s `set_layer_sensitivity` with
`confirmed=True` -- not `models/sensitivity.py`'s bare function directly --
so the existing egress-gate loosening lock (docs/
OLLAMA_ENFORCEMENT_GATE_SCOPE_2026-09-24.md) still applies uniformly: that
lock's whole point is "only a human via the UI can lower a protected layer's
tag, never the model." A human filling out this dialog and clicking Apply
*is* that UI confirmation -- the same trust boundary the chat confirm-card
flow already grants, just via a second, more direct path to it, not a way
around it.
"""

from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QDialog, QFormLayout, QHeaderView, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem,
)

from ..agent.tools._layer_lookup import AmbiguousLayerNameError
from ..agent.tools.sensitivity_tools import (
    set_layer_sensitivity as _set_layer_sensitivity,
    get_layer_sensitivity as _get_layer_sensitivity,
)
from ..models.sensitivity import SENSITIVITY_LEVELS
from ..models import egress_gate as _egress
from ..models.model_view import SCHEMA_DISCLOSURE
from . import dialog_style
from .dialog_messages import push_dialog_message
from ..logger import log_event


class LayerSensitivityDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(QCoreApplication.translate("CartogenAI", "Layer Data Sensitivity"))
        self.resize(500, 620)
        self.init_ui()
        self.refresh_layers()

    def init_ui(self):
        """Redesign (owner, Dec 26: match the panel, simplify, unify): the panel's header, a card listing every layer with its protection,
        a card to change one layer, a closed "About sensitivity tags" for the long explanation, and a footer with Close. The checks and what
        Apply writes are unchanged."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(dialog_style.WindowHeader("shield", QCoreApplication.translate("CartogenAI", "Layer sensitivity"), QCoreApplication.translate(
            "CartogenAI", "Protected layers get an export warning and stay off cloud models while Cloud data protection is on.")))
        area, layout = dialog_style.scroll_page(self)
        outer.addWidget(area, 1)

        layers, layers_body = dialog_style.card(QCoreApplication.translate("CartogenAI", "Layers in this project"))
        self.layer_table = QTableWidget(0, 2)
        self.layer_table.setHorizontalHeaderLabels([QCoreApplication.translate("CartogenAI", "Layer"),
                                                    QCoreApplication.translate("CartogenAI", "Protection")])
        self.layer_table.setAccessibleName(QCoreApplication.translate("CartogenAI", "Layers and their protection"))
        self.layer_table.verticalHeader().setVisible(False)
        self.layer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.layer_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.layer_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.layer_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.layer_table.setMinimumHeight(120)
        self.layer_table.itemSelectionChanged.connect(self._on_table_selection)
        layers_body.addWidget(self.layer_table)
        layout.addWidget(layers, 1)      # the list takes the spare height, not an empty gap

        change, change_body = dialog_style.card(QCoreApplication.translate("CartogenAI", "Change a layer's protection"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.layer_combo = QComboBox()
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        form.addRow(QCoreApplication.translate("CartogenAI", "Layer:"), self.layer_combo)

        self.current_level_label = dialog_style.mark(QLabel(QCoreApplication.translate("CartogenAI", "Current: (no layers loaded)")))
        self.current_level_label.setWordWrap(True)
        form.addRow("", self.current_level_label)

        self.level_combo = QComboBox()
        self.level_combo.addItems(SENSITIVITY_LEVELS)
        form.addRow(QCoreApplication.translate("CartogenAI", "New classification:"), self.level_combo)

        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText(
            QCoreApplication.translate("CartogenAI", "Optional reason, e.g. 'contains individual beneficiary GPS coordinates'")
        )
        form.addRow(QCoreApplication.translate("CartogenAI", "Reason:"), self.reason_edit)
        change_body.addLayout(form)
        apply_row = QHBoxLayout()
        apply_row.addStretch(1)
        self.apply_btn = QPushButton(QCoreApplication.translate("CartogenAI", "Apply"))
        self.apply_btn.setObjectName("successButton")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.clicked.connect(self._apply_clicked)
        apply_row.addWidget(self.apply_btn)
        change_body.addLayout(apply_row)
        layout.addWidget(change)

        about = QVBoxLayout()
        about.setContentsMargins(0, 0, 0, 0)
        about.addWidget(dialog_style.note_label(
            QCoreApplication.translate("CartogenAI", "Tag how sensitive a layer's data is. RESTRICTED/SENSITIVE layers get an export "
            "warning, and are protected from cloud AI providers whenever Settings → "
            "“Cloud data protection” is on. No automatic classification exists -- a "
            "layer is only as sensitive as what you set here.")))
        about.addWidget(dialog_style.note_label(SCHEMA_DISCLOSURE))      # #93: said where the user sets protection, not only in SECURITY.md
        self.about = dialog_style.Disclosure(QCoreApplication.translate("CartogenAI", "About sensitivity tags"), about)
        layout.addWidget(self.about)

        self.close_btn = QPushButton(QCoreApplication.translate("CartogenAI", "Close"))
        self.close_btn.setObjectName("secondaryButton")
        self.close_btn.clicked.connect(self.accept)
        outer.addWidget(dialog_style.footer(self.close_btn))
        dialog_style.apply(self)

    def refresh_layers(self):
        """Re-reads the live project's loaded layers -- called once on open (same
        "read live state when opened" convention as memory_dialog.py's refresh())."""
        self.layer_combo.blockSignals(True)
        self.layer_combo.clear()
        try:
            names = sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="refresh_layers", error_class=type(_exc).__name__, error=True)
            names = []
        self.layer_combo.addItems(names)
        self.layer_combo.blockSignals(False)
        self.apply_btn.setEnabled(bool(names))
        self._fill_table(names)
        self._on_layer_changed()

    def _fill_table(self, names):
        """One row per layer with its protection as the panel words it (its own tag, inherited protection, or untagged)."""
        from ..agent.protection import effective_sensitivity
        layers = list(QgsProject.instance().mapLayers().values())
        self.layer_table.blockSignals(True)
        self.layer_table.setRowCount(len(names))
        for row, name in enumerate(names):
            same = QgsProject.instance().mapLayersByName(name)
            if len(same) != 1:
                text = QCoreApplication.translate("CartogenAI", "Name used twice")
            else:
                info = effective_sensitivity(same[0], layers)
                level, source = info.get("level"), info.get("derived_from")
                text = (f"{level} (from {source})" if source else level) if level else QCoreApplication.translate("CartogenAI", "untagged")
            self.layer_table.setItem(row, 0, QTableWidgetItem(name))
            self.layer_table.setItem(row, 1, QTableWidgetItem(text))
        self.layer_table.blockSignals(False)

    def _on_table_selection(self):
        rows = self.layer_table.selectionModel().selectedRows()
        if rows:
            self.layer_combo.setCurrentIndex(rows[0].row())

    def _on_layer_changed(self, *_args):
        name = self.layer_combo.currentText()
        if not name:
            self.current_level_label.setText(QCoreApplication.translate("CartogenAI", "Current: (no layers loaded)"))
            return
        try:
            result = _get_layer_sensitivity(name)
        except AmbiguousLayerNameError:
            # R10: two layers share this name. Apply refuses it below; the label says why instead of showing one layer's level.
            self.current_level_label.setText(QCoreApplication.translate(
                "CartogenAI", "Current: two or more layers have this name; rename them in the Layers panel first"))
            return
        level = result.get("level")
        reason = result.get("reason")
        derived_from = None
        if not level:
            # PLAN-016 item 2: an untagged layer made from a protected one is protected through lineage; say so instead of "untagged".
            try:
                from ..agent.protection import effective_sensitivity
                layers = QgsProject.instance().mapLayersByName(name)
                if len(layers) == 1:
                    inherited = effective_sensitivity(layers[0], list(QgsProject.instance().mapLayers().values()))
                    level, reason, derived_from = inherited.get("level"), None, inherited.get("derived_from")
            except Exception as _exc:
                log_event("swallowed_exception", tag="Tools", tool="_on_layer_changed", error_class=type(_exc).__name__, error=True)
                level, derived_from = None, None
        from ..agent.protection import sensitivity_label
        text = sensitivity_label(level, reason, derived_from)
        if derived_from:
            level = None            # the combo below shows the layer's OWN tag, which it does not have
        self.current_level_label.setText(text)
        idx = self.level_combo.findText(level) if level else -1
        self.level_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _apply_clicked(self):
        name = self.layer_combo.currentText()
        if not name:
            return
        # Refuse rather than guess which one when the name is ambiguous --
        # set_layer_sensitivity resolves by name and silently acts on
        # mapLayersByName(name)[0], so two layers sharing a name is a real
        # way for this dialog to tag the wrong one (CodeRabbit, PR #57).
        # This is a pre-existing limitation of the by-name tool API itself
        # (shared with the model's own chat-based calls, out of scope to
        # redesign here), but this dialog can at least decline to proceed
        # instead of silently picking one.
        matches = QgsProject.instance().mapLayersByName(name)
        if len(matches) > 1:
            push_dialog_message(
                self, "Layer Data Sensitivity",
                f"'{name}' matches {len(matches)} layers in this project -- rename the "
                "duplicates in the Layers panel first so this can act on the right one.",
                "warning",
            )
            return
        level = self.level_combo.currentText()
        reason = self.reason_edit.text().strip() or None

        # Re-read the CURRENT level fresh here rather than trusting
        # current_level_label's text -- that was fetched when the combo
        # selection last changed, and could be stale by the time Apply is
        # clicked (another confirm click elsewhere, the model re-tagging it
        # mid-turn, or simply a duplicate-named layer if the project has
        # one -- CodeRabbit flagged this on PR #57, 2026-09-28). Passing
        # confirmed=True below bypasses the tool's own loosening-preview
        # step entirely, so this dialog is the ONLY place that gap would
        # otherwise go unchecked -- close it here instead of relying on a
        # label that might not reflect reality anymore.
        fresh = _get_layer_sensitivity(name)
        current_level = fresh.get("level")
        if _egress.is_loosening(current_level, level, strict=_egress.read_strict()):
            reply = QMessageBox.question(
                self, QCoreApplication.translate("CartogenAI", "Layer Data Sensitivity"),
                f"'{name}' is currently {current_level or 'untagged'}. Change it to {level}?\n\n"
                "This layer will no longer be protected from cloud AI providers.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self._on_layer_changed()
                return

        # confirmed=True: this dialog itself IS the UI confirmation the
        # egress-gate loosening lock requires -- see module docstring. The
        # question box above, checked against the freshly-read level, is
        # what actually earns that confirmation for a loosening change.
        result = _set_layer_sensitivity(name, level, reason, confirmed=True)
        if result.get("error"):
            push_dialog_message(self, "Layer Data Sensitivity", f"Failed: {result['error']}", "warning")
            return
        self.reason_edit.clear()
        self._fill_table([self.layer_combo.itemText(i) for i in range(self.layer_combo.count())])
        self._on_layer_changed()
        # rc7 smoke test F15: a successful change used to give no feedback at all, so the operator
        # could not tell whether the click had applied anything.
        push_dialog_message(
            self, "Layer Data Sensitivity", f"'{name}' is now tagged {level}.", "success")
