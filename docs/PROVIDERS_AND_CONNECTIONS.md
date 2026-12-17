# Providers and connections

Cartogen AI needs one connection to a language model. You choose it in **Plugins > Cartogen AI > Connections...** (also the **Connections...** button at the top of **Settings**). The window lists every connection on the left, grouped by where your prompts go; the page for the one you click is on the right. Looking at a page changes nothing: press **Use this connection** to make it the one in use, then OK. The small dropdown in the panel header switches between connections you have already set up.

<p align="center"><img src="images/connections-openrouter.png" alt="The Connections window with OpenRouter selected: API key field, Test button, model box" width="640"></p>

A mark beside each name shows its state: ✓ ready or checked this session, ● a key or program is set, ○ not set.

## The connections

| Group | Connection | Needs | Where your prompts go |
|---|---|---|---|
| Hosted | **OpenRouter** (default) | An API key. A free tier exists: https://openrouter.ai/keys | OpenRouter, then the model vendor |
| Hosted | **Gemini** | An API key: https://aistudio.google.com/apikey | Google |
| Local | **Ollama** | A running Ollama server; no key. Default address `http://localhost:11434/v1/chat/completions` | Nowhere: it stays on your machine or network |
| Your own CLI login (experimental) | **Claude Code CLI**, **Codex CLI**, **Antigravity CLI** | The program installed and signed in on this computer | The vendor behind that program |
| Data services | **NASA FIRMS** | A free map key, only for `fetch_nasa_active_fires` | NASA |

OpenAI and Claude API clients exist in the code but are not offered (they were never tested). A provider saved by an older version falls back to OpenRouter. The Gemini CLI is no longer offered: Google stopped serving personal accounts through it on 18 June 2026; use the Antigravity CLI or the Gemini API key connection. The hosted Cartogen AI gateway and the account dialog are gone because no hosted service exists.

<p align="center"><img src="images/connections-gemini.png" alt="The Gemini page of the Connections window" width="520"> <img src="images/connections-ollama.png" alt="The Ollama page: endpoint address, Test button, model box" width="520"></p>

## Set up a hosted provider (OpenRouter or Gemini)
1. Open **Connections...**, click the provider.
2. Paste the API key. When you leave the field the live model list is fetched.
3. Pick a model, or leave **auto (recommended)**: simple requests go to a cheaper model and long multi-step requests to a stronger one, by the wording and length of the request.
4. **Test** to check the key, then **Use this connection**, then OK.

Keys are kept in the QGIS Authentication Manager (encrypted) or, if that is not available, in memory for the session only; never as plain text in settings. If QGIS had to fall back to unencrypted storage, you get a warning.

## Work offline with Ollama
Install Ollama and pull a model (for example `llama3.1`). Click **Ollama**, check the address, press **Test**, pick the model, **Use this connection**. Nothing leaves your computer, which makes this the choice for sensitive data and for field work with no internet. Data-fetching tools (HDX, OpenStreetMap, satellite search) still need a connection of their own; analysis on layers already in the project does not. Local models differ widely in how well they call tools, so check the result against the tool lines in the chat. A local server on your own network is never treated as "cloud" by the data-protection setting.

## Use a CLI login you already have (experimental)
For Claude Code, Codex or Antigravity. Tick **Allow CLI logins (experimental)**, then open the program's page. One main button is always the next step:
- **Copy install command**: the program was not found. Paste the command in a terminal, then press **Detect again**. If it works in your terminal but not here, press **Browse...** and pick the program.
- **Sign in...**: opens the program's own sign-in in a terminal or browser. Finish it there; the window notices, tests the connection and starts using it.
- **Connect**: signed in; asks the program one short test question (a few tokens of your plan).
- **Use this connection**: tested and ready.

The first time you connect one you are asked to agree: the conversation, including any layer or attribute data a tool returns, goes to that vendor, so treat it as a cloud provider. Cartogen AI never sees or stores your login. The **Model (optional)** box is a drop-down you can also type in; leave it on auto to use the program's default. The CLI connections are marked experimental because they have not been run against every release of each program; if one fails, the message names the step.

## Chat router (not in Settings yet)
A router that spreads one chat over two or more CLI accounts (priority order, failover, load sharing, a separate login folder per account) is implemented and unit-tested (PLAN-088). It is **hidden from Settings until the next release** because its Settings page could not be checked in a live QGIS. Do not rely on it.

## Data protection and providers
**Settings > Cloud data protection** (Off, Warn only, Block) decides what happens when a tool would send a layer you tagged RESTRICTED or SENSITIVE to a cloud connection. See [SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md) and [SECURITY.md](../SECURITY.md). Whichever connection you use, a cloud provider is always told each layer's name, geometry type, CRS and feature count so it can plan; do not put sensitive information in a layer's name.
