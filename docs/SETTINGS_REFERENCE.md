# Settings reference

Open **Plugins > Cartogen AI > Settings...** The window is one scrolling page in five numbered sections; **OK** saves, **Cancel** discards. The connection in use and a **Connections...** button are at the top (see [PROVIDERS_AND_CONNECTIONS.md](PROVIDERS_AND_CONNECTIONS.md)).

<p align="center"><img src="images/settings-dialog.png" alt="The whole Settings window: privacy, how the assistant works, personas, print layouts, diagnostics" width="560"></p>

## 01 Privacy and data protection
- **Cloud data protection** (Off / Warn only / Block). Protects layers you have tagged RESTRICTED or SENSITIVE, and layers derived from them, from being sent to a cloud provider. **Block** stops the tool call; **Warn only** lets it run and tells you. It applies only while a cloud connection is in use. Off is the default; set it to Block once your deployment has completed its data-protection sign-off for protection, incident or displacement data. It guards against mistakes, not against someone determined to bypass it (see [SECURITY.md](../SECURITY.md)).
- **Treat layers with no sensitivity tag as protected.** Stricter: an untagged layer counts as sensitive.
- **Save the conversation in the project file** (on by default). The chat travels with the `.qgz`; turn it off for projects that discuss sensitive material. Use **Clear Saved Chat** in the Memory window to delete what was saved.
- **Save project notes/memory in the project file and sidecar database** (off by default).

Tag a layer by asking ("tag the incident layer SENSITIVE"). Layers tagged this way need an explicit confirmation before they are exported, and maps made from them say so.

## 02 How the assistant works
- **Open the Cartogen AI panel when QGIS starts.**
- **Suggest clarified prompt rewrites before sending** (off): a refined version of your request is offered first.
- **Show the prompt and reasoning before sending** (on): when your request matches a task in the task register, the exact prompt about to be sent is shown with the reasoning, and you can send your own wording instead.
- **Max tool-call rounds per request** (default 20) and **Max tokens per request** (default 450000): limits that keep one request's cost in your hands.
- **Ask before downloads larger than** (default 50 MB): bigger downloads wait for your Apply.
- **Backup servers**: try backup OpenStreetMap (Overpass) servers when the main one is busy.
- **Experimental options** (collapsed, off): *Include print layouts, map themes and project metadata in context* and *Require a stated plan before destructive or export/report actions*.

## 03 Who the assistant writes for
**Primary** and **Secondary persona** pick from 15 personas (for example GIS Generalist, Humanitarian Aid / Crisis Response). A panel lists what the assistant can do for them, what data it can read, and which features are checked by automatic tests; every tool stays available whichever you choose. **Edit My Profile...** opens your role, QGIS experience and communication style, saved as a plain `user_profile.md` in your QGIS profile folder. See [PERSONA_CATALOGUE.md](PERSONA_CATALOGUE.md).

<p align="center"><img src="images/persona-picker.png" alt="The persona picker with the readiness panel" width="440"> <img src="images/onboarding.png" alt="The first-run dialog: role, experience, communication style, personas" width="440"></p>

The first-run dialog (right) appears once; **Skip for now** changes nothing and the choice can be made later here.

## 04 Print layouts
- **Print layout title colour** (default slate `#1f2d3a`).
- **Layout disclaimer** (on) and **Disclaimer wording**: the boundary and data-sensitivity line in the footer; empty wording uses the standard text, or enter your organisation's.
Page size, export preset, logo and footer lines come from map profiles: [MAP_PROFILES.md](MAP_PROFILES.md). See [OUTPUTS_AND_LAYOUTS.md](OUTPUTS_AND_LAYOUTS.md).

## 05 Diagnostics
For testing and support; these write raw request data to local folders and upload nothing. **Diagnostic recording**: an evidence folder per request (every tool call's arguments and results, timings, layers created, copies of written files with SHA-256, a canvas screenshot) and a record of every model request and reply. **This computer**: a read-out of the QGIS, Python and package versions for a bug report. Check an evidence folder before sharing it; it holds raw values.

## Other windows
- **Layer context picker**: the layer button in the chat input row. Choose which layers' schema and a sample of rows are sent with the question. Unticked layers are not sent. Layers tagged sensitive start unticked.

<p align="center"><img src="images/layer-context-picker.png" alt="The layer context picker listing the project's layers with tick boxes" width="420"></p>

- **Memory** (header button): project notes the assistant keeps, export of your data, **Clear Saved Chat**.
- **Task Manager / task inspector**: multi-step requests show a plan with progress; open a task to retry, edit and resend a failed step.
- **Open workflow file...**: import a shared workflow and map its roles to your layers ([WORKFLOW_FILES.md](WORKFLOW_FILES.md)).
- **MCP server (local)...**: see [INTEGRATIONS.md](INTEGRATIONS.md).
