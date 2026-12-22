<!-- keep in sync with README-zh.md -->
<div align="center">

<img src="docs/assets/readme/icon.png" alt="PageTide icon" width="112">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="app/static/wordmark-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="app/static/wordmark.png">
  <img src="app/static/wordmark.png" alt="PageTide" width="320">
</picture>

**An open-source research assistant for discovering and organizing papers.**

PageTide learns your research profile, recommends new papers every day, and keeps them in a library you own.

Lightweight &nbsp;·&nbsp; Easy &nbsp;·&nbsp; Efficient &nbsp;·&nbsp; Open source

English · <a href="README-zh.md">简体中文</a>

[![Release](https://img.shields.io/github/v/release/Chandery/PageTide?style=flat-square&color=086EF5)](https://github.com/Chandery/PageTide/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-086EF5?style=flat-square)](LICENSE)
![Platform](https://img.shields.io/badge/platform-macOS%20Apple%20Silicon%20%7C%20macOS%20Intel%20%7C%20Windows%20x64-555?style=flat-square)

[![Download PageTide](https://img.shields.io/badge/Download-PageTide-086EF5?style=for-the-badge)](https://github.com/Chandery/PageTide/releases/latest) [![Website](https://img.shields.io/badge/Website-pagetide.chandery.org-12315c?style=for-the-badge)](https://pagetide.chandery.org/)

**[pagetide.chandery.org](https://pagetide.chandery.org/)** · try the profile demo in your browser

<a href="https://pagetide.chandery.org/"><img src="docs/assets/readme/cover.jpg" alt="PageTide: papers that fit your research" width="880"></a>

</div>

https://github.com/user-attachments/assets/f112d8d3-b9d1-4974-911c-ac7c90770422

<p align="center"><sub>Music by Pumpupthemind</sub></p>

**Stop scrolling feeds. Start the day with papers that fit your research.** PageTide searches arXiv, OpenAlex and, if you switch it on, CNKI every morning, ranks what it finds against a research profile you can read and edit, and keeps the papers you save in a library of your own. Ranking runs on your computer without AI; AI explains your picks and answers your questions.

## Use it inside your AI assistant

Connect PageTide once, and the assistant you already work with can read your library. It goes through a local [MCP](https://modelcontextprotocol.io) server that comes with the app.

### Supported assistants

<table>
<tr>
<td align="center"><img src="docs/assets/readme/agents/claude.svg" width="24" height="24" alt="Claude Desktop"><br>Claude Desktop</td>
<td align="center"><img src="docs/assets/readme/agents/claude.svg" width="24" height="24" alt="Claude Code"><br>Claude Code</td>
<td align="center"><img src="docs/assets/readme/agents/codex.png" width="24" height="24" alt="Codex"><br>Codex</td>
<td align="center"><img src="docs/assets/readme/agents/antigravity.png" width="24" height="24" alt="Antigravity"><br>Antigravity</td>
<td align="center"><img src="docs/assets/readme/agents/deepseek.svg" width="24" height="24" alt="DeepSeek Harness (DSH)"><br>DeepSeek Harness (DSH)<br><sub>experimental</sub></td>
</tr>
</table>

Any other MCP client can be [set up by hand](#connect-it).

<sub>Names and logos belong to their owners; PageTide is not affiliated with them.</sub>

- **Ask about your own papers:** projects, profile, saved and recommended papers, today's picks and paper text. It can also tell whether you have already seen a paper, and export BibTeX.
- **Links that open the passage:** click one in the answer and PageTide turns to that page and marks the sentence. Links can also open your profile or library.
- **One click to connect**, from Settings.
- **Read-only:** the assistant cannot change anything, and PageTide uploads nothing and calls no model for this.

<p align="center"><img src="docs/assets/readme/en-assistant.png" alt="A real Codex answer about a paper in the demo project, with links to the passages and the profile" width="660"></p>
<p align="center"><sub>A real answer from Codex using the demo project, unedited</sub></p>

<table>
<tr>
<td width="44%"><img src="docs/assets/readme/en-link-reader.png" alt="PageTide's reader opened by a link, with the quoted words highlighted"></td>
<td width="56%"><img src="docs/assets/readme/en-connect.png" alt="Settings, Connect AI assistants: one button per assistant"></td>
</tr>
<tr>
<td align="center"><sub>Following a link: the quoted words are marked</sub></td>
<td align="center"><sub>One button per assistant</sub></td>
</tr>
</table>

### Connect it

1. Open **Settings → Connect AI assistants** and turn on "Let AI assistants read PageTide".
2. Press "Connect" next to your assistant. PageTide adds itself to that assistant's configuration (backing the file up first) and installs a Skill that tells it when to use PageTide and what it must not do (a Skill file you had edited there is backed up before it is replaced). On a Mac, move PageTide to Applications before connecting. "Disconnect" takes it out again.
3. Restart the assistant and try the prompts below.

Your assistant is not listed, or you prefer to write the configuration yourself: open "Set up by hand" and copy the snippet. No data of your own yet? Add `--demo` to the end of the launch arguments to try the offline demo library first.

### Things to ask

| You want to | Ask |
| --- | --- |
| Read a project against your code | "Which papers in my PageTide demo project are closest to what `model/attention.py` in this repo does?" |
| Check your profile | "Given what this repo is working on now, which keywords should my profile add or drop?" |
| Skip papers you have seen | "A colleague sent these (arXiv ids). Which ones have I already seen or handled in PageTide?" |
| Today's picks | "What did PageTide recommend today, and which one helps my current experiment most?" |
| Write related work | "Write a related-work paragraph from the papers I saved under 'Efficient attention', with BibTeX." |
| Ask about one paper | "How does the method of “…” in my library differ from its baseline?" |

**Links back into PageTide**: when the assistant talks about a detail it can add a link that opens PageTide at that page with the sentence highlighted, or jumps to a project's profile or library. Try: "Explain how “…” is trained, with a link after each point that opens the passage in PageTide." A link only navigates: it changes and downloads nothing. The link is an address on your own computer (`http://127.0.0.1:38517/...`), so chat windows keep it clickable; your browser appears for a moment and hands over to PageTide (allow it the first time it asks).

> [!NOTE]
> - Once you turn it on, what the assistant reads (projects, profile, papers) goes to the model service you use. PageTide itself sends nothing. Your notes, annotations, Q&A history and keys are never given to the assistant.
> - Full text exists only for papers you opened in PageTide's reader; otherwise the assistant reads the local PDF or tells you it only used the abstract.
> - Changing the profile, rating and saving papers still happens in PageTide; the assistant can only suggest.

## By the numbers

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/numbers-band-en-dark.svg">
  <img src="docs/assets/readme/numbers-band-en-light.svg" alt="PageTide by the numbers: 0 model tokens to rank papers and learn your profile; 0 accounts, servers or telemetry; 27 MB download on Apple Silicon Macs, 19 MB on Windows; 3 paper sources: arXiv, OpenAlex and CNKI" width="880">
</picture>

<sub>Ranking runs on your computer, without AI. Sizes are the current release downloads.</sub>

## Features

**Use it from your AI assistant.** Connect with one click, ask about your own library, and follow links that open the exact passage ([details](#use-it-inside-your-ai-assistant)). Supported assistants:

<p><img src="docs/assets/readme/agents/claude.svg" width="20" height="20" alt="Claude Desktop" align="top">&nbsp;Claude Desktop &nbsp;·&nbsp;
<img src="docs/assets/readme/agents/claude.svg" width="20" height="20" alt="Claude Code" align="top">&nbsp;Claude Code &nbsp;·&nbsp;
<img src="docs/assets/readme/agents/codex.png" width="20" height="20" alt="Codex" align="top">&nbsp;Codex &nbsp;·&nbsp;
<img src="docs/assets/readme/agents/antigravity.png" width="20" height="20" alt="Antigravity" align="top">&nbsp;Antigravity &nbsp;·&nbsp;
<img src="docs/assets/readme/agents/deepseek.svg" width="20" height="20" alt="DeepSeek Harness (DSH)" align="top">&nbsp;DeepSeek Harness (DSH) (experimental)</p>

Any other MCP client can be [set up by hand](#connect-it).

**Daily picks, explained.** Each morning a short list of new papers ranked against your profile. Every card has a one-line AI preview: what the paper says and why it matters to you. Save it, or mark it **Not interested** or **Too hard** in one click.

**A profile you can read and edit.** No black box. See the terms behind every pick, pin keywords, remove tags, undo any feedback. It learns only from what you do on purpose: doing nothing never counts as a dislike, and Too hard is not a dislike either.

**A library that connects itself.** Saved papers become a list and a graph of related work. Open-access PDFs are archived locally. AI can suggest categories, but nothing changes until you confirm, and every change can be undone.

**Highlight. Ask. Understand.** Read the PDF inside PageTide, select a sentence, then translate it or ask about it. The answer appears beside the page. Click a citation to jump to it, look up a word like in a dictionary, and link your notes with @.

**Bring what you have.** Import PDF files or folders (subfolders become categories), or a Zotero collection exported as BibTeX or RIS.

**A weekly report** of what you saved, what you skipped and which directions grew, plus an offline demo project with a guided tour, English and Chinese interface, light and dark themes, and in-app updates.

<table>
<tr>
<td width="50%"><img src="docs/assets/readme/en-today.png" alt="Today's picks with AI previews"></td>
<td width="50%"><img src="docs/assets/readme/en-reader-ask.png" alt="Highlight a sentence and ask about it"></td>
</tr>
<tr>
<td align="center"><sub>Today's picks, each with an AI preview</sub></td>
<td align="center"><sub>Highlight a sentence, ask, get an answer beside the page</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/readme/en-profile.png" alt="Interest profile"></td>
<td width="50%"><img src="docs/assets/readme/en-graph.png" alt="Library graph"></td>
</tr>
<tr>
<td align="center"><sub>A profile you can read: terms, pins and feedback</sub></td>
<td align="center"><sub>Your library as a graph of related papers</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/readme/en-import.png" alt="Import page"></td>
<td width="50%"><img src="docs/assets/readme/en-weekly.png" alt="Weekly report"></td>
</tr>
<tr>
<td align="center"><sub>Import PDF folders or a Zotero export</sub></td>
<td align="center"><sub>A weekly report of what changed</sub></td>
</tr>
</table>

## Connect your services

PageTide works out of the box on arXiv. Add your own keys, or switch on CNKI, for more sources and the AI features. Everything is optional and lives in **Settings**.

| Service | Used for | Key | Get one |
| --- | --- | --- | --- |
| **DeepSeek** | AI previews, follow-up questions, selection translation, AI-guided project setup, category suggestions | Your own API key | [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) |
| **arXiv** | New preprints every day | None needed | n/a |
| **OpenAlex** | Journal and conference papers | Optional. A free key raises the daily allowance about 10 times (1,000 to 10,000 credits) | [OpenAlex API keys](https://help.openalex.org/api-reference/authentication) |
| **CNKI** (desktop app) | Chinese-language papers. Off by default; switch it on in Settings → Sources. The app searches CNKI in its own hidden window with up to 3 Chinese keywords per project, at most 100 new papers per project per refresh. If CNKI shows its slider puzzle, the window opens for you to slide it; PageTide never solves it for you. Download PDFs from CNKI yourself. | None needed | n/a |

> [!NOTE]
> You type every key into Settings yourself. Keys are saved in a local file inside PageTide's data folder, never in the settings file, and each key is sent only to the service it belongs to. There is no PageTide server.

## Getting started

1. **Download** PageTide for macOS or Windows (see [Download](#download)) and open it.
2. **Pick a language and a look**, then follow the short tour through the demo project. It is offline and needs no key.
3. **Create your project**: Quick start (one sentence, one AI call), AI guided (chat until the keywords feel right) or Manual (no AI).
4. **Add your keys** in Settings if you want AI and more sources (see [Connect your services](#connect-your-services)).
5. **Press Pick today's papers.** Save what you like, mark the rest, and watch the profile follow.

## Private by design

> [!NOTE]
> - Your papers, profile and notes are stored on your computer only.
> - No account, no telemetry, no cloud sync.
> - Recommendations, the profile and the library work offline and use no model tokens.
> - AI features are optional and use your own DeepSeek API key.

## Download

| Platform | File |
| --- | --- |
| macOS (Apple Silicon) | [`PageTide-macos-arm64.zip`](https://github.com/Chandery/PageTide/releases/latest) · 27 MB |
| macOS (Intel) | [`PageTide-macos-x64.zip`](https://github.com/Chandery/PageTide/releases/latest) · 29 MB |
| Windows (x64) | [`PageTide_<version>_x64-setup.exe`](https://github.com/Chandery/PageTide/releases/latest) · 19 MB |

<details>
<summary>First launch: the app is not signed</summary>

PageTide is an independent open-source project and has no paid code-signing certificate, so your system will warn you the first time.

- **macOS:** unzip, drag PageTide to Applications, then right-click it and choose Open. Or go to System Settings, Privacy & Security, and click Open Anyway. If macOS says the app is damaged, run `xattr -dr com.apple.quarantine /Applications/PageTide.app` in Terminal.
- **Windows:** when SmartScreen says "Windows protected your PC", click More info, then Run anyway. The installer is per-user and needs no administrator rights.

</details>

## FAQ

<details>
<summary><b>Where is my data stored?</b></summary>

On your computer only. On macOS it is `~/Library/Application Support/PageTide`, on Windows `%LOCALAPPDATA%\PageTideData`. The path is also shown in Settings under Storage and export, where you can export everything.

</details>

<details>
<summary><b>Does it work without a DeepSeek key?</b></summary>

Yes. Recommendations, the profile, the library, import and PDF archiving all work offline and use no model tokens. The key only adds AI previews, follow-up questions, translation, AI-guided setup and category suggestions.

</details>

<details>
<summary><b>How much do the AI features cost?</b></summary>

You pay DeepSeek directly, at DeepSeek's prices, with your own key. PageTide sends only the text each feature needs (never your whole library), records every request's token use in Settings under AI usage records, and one checkbox turns AI off.

</details>

<details>
<summary><b>Can I use Chinese-language papers?</b></summary>

Yes. Tick Chinese as a paper language when you create a project and switch on CNKI in Settings → Sources, or just use OpenAlex. CNKI may ask you to slide a puzzle now and then, and you download its PDFs yourself.

</details>

<details>
<summary><b>How do I update?</b></summary>

PageTide checks for updates itself and shows a banner. You can also press Check for updates in Settings.

</details>

## Contributing

**Contributions of every kind are welcome.** Found a bug? Have an idea? Spotted a typo, or want to translate a screen? Open an [issue](https://github.com/Chandery/PageTide/issues) or send a pull request. You do not need to be an expert, and small fixes are as welcome as new features.

- **Report a bug or suggest a feature:** [open an issue](https://github.com/Chandery/PageTide/issues). Screenshots help, and please leave out any API keys.
- **Improve the docs or translations:** just edit and open a PR.
- **Write code:** for bigger changes, start with an issue so we can agree on the direction first. Setup, tests and build commands are in [CONTRIBUTING.md](CONTRIBUTING.md).

If PageTide saves you time, a star on GitHub helps other researchers find it.

## Acknowledgments

Thank you to arXiv for use of its open access interoperability. PageTide also builds on [OpenAlex](https://openalex.org), [CNKI](https://www.cnki.net), [Tauri](https://tauri.app), [pdf.js](https://mozilla.github.io/pdf.js/), [Cytoscape.js](https://js.cytoscape.org), [KaTeX](https://katex.org), [NetworkX](https://networkx.org) and [Lucide](https://lucide.dev). Promo video music by Pumpupthemind.

## License

[MIT](LICENSE) © Chandery
