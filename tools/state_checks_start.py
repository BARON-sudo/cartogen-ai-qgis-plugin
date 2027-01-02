"""Run by QGIS at start-up (qgis --code) from RUN_STATE_CHECKS.bat: enables the Cartogen plugin, runs tools/state_checks.py, writes
results/STATE_CHECKS.txt and closes QGIS. CARTOGEN_STATE_DIR names the package folder. A failure is written into the results file, never lost."""
import os
import sys
import traceback

package = os.environ.get("CARTOGEN_STATE_DIR", "")
if package:
    sys.path.insert(0, os.path.join(package, "tools"))
    from qgis.PyQt.QtCore import QTimer

    def _go():
        results = os.path.join(package, "results")
        os.makedirs(results, exist_ok=True)
        try:
            import qgis.utils as qu
            if "cartogen_ai_plugin" not in qu.active_plugins:
                qu.loadPlugin("cartogen_ai_plugin")
                qu.startPlugin("cartogen_ai_plugin")
            from qgis.PyQt.QtWidgets import QApplication, QDialog
            for w in QApplication.topLevelWidgets():            # a start-up window (a welcome or tips dialog) would sit over every check
                if isinstance(w, QDialog) and w.isVisible():
                    w.reject()
            import state_checks
            state_checks.run_all(package)
        except Exception:                               # nothing may escape a Qt timer unseen
            with open(os.path.join(results, "STATE_CHECKS.txt"), "a", encoding="utf-8") as fh:
                fh.write("THE STATE CHECKS COULD NOT RUN:\n" + traceback.format_exc() + "\n")
        finally:
            if os.environ.get("CARTOGEN_STATE_KEEP_OPEN") != "1":
                from qgis.core import QgsApplication, QgsProject
                QgsProject.instance().clear()
                QgsProject.instance().setDirty(False)
                QTimer.singleShot(500, QgsApplication.instance().quit)

    QTimer.singleShot(5000, _go)          # after the main window and plugins are up
else:
    print("state checks: CARTOGEN_STATE_DIR is not set; run RUN_STATE_CHECKS.bat")
