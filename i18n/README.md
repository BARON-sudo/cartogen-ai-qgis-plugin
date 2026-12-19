# Translations

`cartogen_ai.ts` is the source catalogue: every string the code marks for translation with `QCoreApplication.translate("CartogenAI", "...")` or
`self.tr("...")`. It is generated, never edited by hand: `python tools/make_ts.py` rewrites it (a test fails when it is out of date).

To add a language:
1. Copy `cartogen_ai.ts` to `cartogen_ai_<locale>.ts` (for example `cartogen_ai_de.ts`) and set `language="de"` on the `<TS>` line.
2. Translate it in Qt Linguist, then compile it: `lrelease i18n/cartogen_ai_de.ts` produces `cartogen_ai_de.qm`.
3. Commit the `.ts` and the `.qm`. The plugin loads `cartogen_ai_<locale>.qm` (then `cartogen_ai_<language>.qm`) for the language QGIS runs in, and
   loads nothing when no such file exists.

Not marked for translation: text built at run time (f-strings with values), the long Help pages, messages the assistant writes to the chat, tool
descriptions the model reads, and the log. They stay English.
