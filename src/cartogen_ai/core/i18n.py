"""Which translation file to load. Pure (no Qt), so it is unit-tested without QGIS.

QGIS plugins ship `i18n/<plugin>_<locale>.qm` (compiled from the `.ts` files by Qt's `lrelease`). The loader used to look for `i18n/<xx>.qm`,
a name nothing in the repository produces, and read QGIS's `locale/userLocale` even when the person had not switched the override on
(QGIS then ignores that value and uses the operating system's language). Audit 2026-12-18."""
import os

CATALOGUE = "cartogen_ai"


def locale_to_use(override_flag, user_locale, system_locale):
    """The locale name QGIS itself would use: the person's choice when the override is on, otherwise the system's. '' when neither is known."""
    chosen = user_locale if override_flag else system_locale
    return str(chosen or "").strip()


def candidates(plugin_dir, locale):
    """Paths to try, most specific first: `i18n/cartogen_ai_de_DE.qm`, then `i18n/cartogen_ai_de.qm`. [] for an empty or C locale."""
    locale = str(locale or "").strip()
    if not locale or locale.lower() in ("c", "posix"):
        return []
    names = [locale]
    if "_" in locale:
        names.append(locale.split("_", 1)[0])
    return [os.path.join(plugin_dir, "i18n", f"{CATALOGUE}_{name}.qm") for name in names]


def first_existing(paths, exists=os.path.isfile):
    """The first path that is a file, or None: a locale with no shipped translation loads nothing and references no missing file."""
    for path in paths:
        if exists(path):
            return path
    return None
