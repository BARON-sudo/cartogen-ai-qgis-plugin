# Integrations: Processing Toolbox, local MCP server, workflow files

## QGIS Processing Toolbox
The plugin registers a Processing provider, **Cartogen AI**, so two analyses run outside the chat: in the Toolbox, in the Graphical Modeler, in batch processing and from the `qgis_process` command line.
- **Optimal Hub Siting (Demand Coverage)** (`cartogen:optimalhubsiting`), group *Logistics & Network*: picks hub locations that cover the most demand.
- **Service Area from Network** (`cartogen:calculateservicearea`), group *Logistics & Network*: the area reachable from facilities over a road network within a travel cost.
In the chat, the same analyses are the tools `optimal_hub_siting` and `calculate_service_area`; the assistant can also find and run any other Processing algorithm (`find_processing_algorithm`, `run_processing_batch`, `run_processing_model`).

## Local MCP server (for other AI clients)
**Plugins > Cartogen AI > MCP server (local)...** starts a small server so another AI client (a desktop assistant, a coding agent) can use the plugin's tools on your open project.
- It is **off every time QGIS starts**; only you turn it on, after a plain warning. The address and a one-time token are shown once and kept in memory only.
- It listens on `127.0.0.1` only, as streamable HTTP at `POST /mcp`.
- Read tools run at once. **Write tools run only after you say yes to that exact call** in a dialog; no answer is a no.
- Every call goes through the data-protection gate in Block mode, whatever your own setting: a layer tagged RESTRICTED or SENSITIVE, or derived from one, is refused with no override.
- Arguments a tool does not advertise (such as `confirmed`) are dropped.
Not verified against Claude Desktop, Claude Code or Cursor: the protocol is implemented from the specification and tested with the project's own client only.

## Workflow files
A workflow file records an analysis's steps so a colleague can point it at their own layers and run it. **Plugins > Cartogen AI > Open workflow file...** shows a dialog that maps each role in the file to a layer in your project and enables **Run** only when every role is mapped. See [WORKFLOW_FILES.md](WORKFLOW_FILES.md). `save_workflow_preset`, `run_monitoring_workflow` and `schedule_recurring_workflow` re-run a saved sequence and compare it with the last run.

## Local base data
Large boundary, building and OpenStreetMap downloads can be done once and reused; see "Local base data" in the [User guide](USER_GUIDE.md).
