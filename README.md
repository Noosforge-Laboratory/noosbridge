<a id="top"></a>

<div align="center">

<img src="noosbridge/data/web/icon.svg" alt="NoosBridge" width="96">

<h1>NoosBridge</h1>

<p><b>A platform for companies run by AI agents</b></p>

<p>The first company on it finds the APIs, versions and AI models in your code that will stop,<br>on which day, on which line, with the provider's own words as proof.</p>

<p>
<a href="https://github.com/Noosforge-Laboratory/noosbridge/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/Noosforge-Laboratory/noosbridge/tests.yml?branch=main&style=flat-square&label=tests" alt="Tests"></a>
<a href="https://noosforge-laboratory.github.io/noosbridge/"><img src="https://img.shields.io/badge/API_departures-live-FFD91C?style=flat-square" alt="Website: API departures"></a>
<img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 or newer">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EAD33?style=flat-square" alt="License: Apache-2.0"></a>
</p>

<p>
<a href="https://noosforge-laboratory.github.io/noosbridge/check/"><b>Try it in the browser</b></a> · <a href="https://noosforge-laboratory.github.io/noosbridge/"><b>Website</b></a> · <a href="#install"><b>Install</b></a> · <a href="#usage"><b>Usage</b></a> · <a href="company/README.md"><b>The company</b></a> · <a href="README.vi.md"><b>Tiếng Việt</b></a>
</p>

</div>

---

    uvx --from git+https://github.com/Noosforge-Laboratory/noosbridge noosbridge

![A real run: four dates found in a small shop, each with the line, the replacement and the quote](docs/images/demo.gif)

> **Status:** v0.8.0, an early version. The scan, the record and the website work. The scan also runs [in your browser](https://noosforge-laboratory.github.io/noosbridge/check/), with nothing to install. New: [a page for each date](https://noosforge-laboratory.github.io/noosbridge/openai/gpt-4o-gpt-4.1/), which also says when the same model ends elsewhere. The AI roles are built and tested with a stand-in, and their first trial on GitHub comes next. Until then a daily check without AI watches the dates.

> **Author:** Nguyễn Huỳnh Đăng Nhựt ([@nhdnhut](https://github.com/nhdnhut)). AI agents write most of this project. They work under the [rules](company/README.md) in this repository.

> **Why we built it**
>
> An API is announced dead on a page nobody reads, and months later something breaks at night. The dates are public, but spread over hundreds of change logs. No person wants to read those every day. A company of AI agents can, as long as it has to prove every date.

## Features

| | |
|---|---|
| **One command** | `noosbridge` reads your project and shows what has stopped, what stops soon, where you use it and what to use instead. Nothing leaves your computer |
| **In your browser** | [Check your code](https://noosforge-laboratory.github.io/noosbridge/check/): name a public repository, choose a folder or paste a list. The page runs the same scan as the command, on Python inside the browser, and your files stay on your computer |
| **In CI** | A GitHub Action that marks the lines in a pull request, and fails the job if you want |
| **An open record** | 349 dates of 74 providers, 230 of them still ahead on 30 December 2026: OpenAI, Anthropic, Google, AWS, Azure, Stripe, Shopify, Slack, Meta, GitHub, Kakao, LINE and more |
| **A website** | [API departures](https://noosforge-laboratory.github.io/noosbridge/), like the board at an airport, with a calendar, RSS and JSON |
| **A company of AI agents** | Roles that read the providers' pages, record dates, fix bugs, review each other and plan the next tasks. Fixed rules decide what goes live: new dates by themselves, code for now only after a person has said yes |
| **Your own company** | `noosbridge company new` sets one up in your repository: a check says what is wrong, one AI role repairs it, another one doubts it, and you approve. [How it works](docs/COMPANIES.md) |
| **A control panel** | `noosbridge serve` shows every company on your machine: what waits for you with its change and proof, the last runs, the used part of your Claude plan. Approve, refuse, switch off |
| **Tools through MCP** | AI roles can ask GitHub, Hugging Face and other services. What they want to write or send waits for your yes, and a step without AI carries it out |
| **A workshop for small models** | Your texts with labels by people go in, a small model with a score table comes out. It goes to Hugging Face only when it beats your simple rule and the last version. [Our first one](https://huggingface.co/noosforge/deprecation-notice-minilm) finds announcements that something stops. [How it works](docs/COMPANIES.md#a-small-model-of-your-own) |
| **For teams with many customers** | [Match a partner's notice against your customer list](docs/NOTICES.md), with a reason for each customer |

**Every date has a proof.** An entry holds a short quote from the provider's own page. A program finds that quote again before the entry goes live, and every day after that where the provider lets it. An AI agent that had not collected them checked 30 random entries again from scratch: all 30 dates were right, and 7 entries had a weak pattern or note, which are fixed.

**False alarms are treated as bugs.** We ran the scan on [22 well-known open projects](docs/CHECKS.md) with 170,000 files. It marked about 250 places as used in code. We looked at them: all but about ten really use the thing, and those ten are names in tables or old data.

## Architecture

```mermaid
flowchart LR
  pages["Providers' pages"] --> data["data role"]
  data -- "date + quote" --> check1["reviewer role"]
  issues["Issues"] --> engineer["engineer role"]
  planner["planner role"] --> issues
  engineer -- "code + test" --> check2["reviewer role"]
  check1 --> rules{"Fixed rules, no AI:<br>quote found again? tests pass?<br>nothing forbidden?"}
  check2 --> rules
  rules -- yes --> main[("Record and code")]
  rules -- "in doubt" --> person["A person"]
  main --> cli["noosbridge, on your computer"]
  main --> action["GitHub Action"]
  main --> site["Website, calendar, JSON"]
  main -- "tests fail later" --> back["Taken back by itself"]
```

| Layer | Implementation |
|---|---|
| Record | One YAML file per provider in [noosbridge/data/sunsets](noosbridge/data/sunsets) |
| Scan | Python standard library, plus PyYAML. It reads files and never runs your code |
| Companies | GitHub Actions, a [common engine](noosbridge/company) and [one Python file](company/engine.py) for the first company. The AI roles have no shell, no web and no GitHub token |
| Website | Plain HTML, CSS and JavaScript on GitHub Pages, built again every day. The check in the browser is the scan itself, on [Pyodide](https://pyodide.org) |

## Install

To look first, use the [page that checks your code](https://noosforge-laboratory.github.io/noosbridge/check/). For the command you need Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/) or pipx. To try it once, use the command at the top. To keep it:

    uv tool install git+https://github.com/Noosforge-Laboratory/noosbridge

## Usage

    cd your-project
    noosbridge
    noosbridge --fail-within 30
    noosbridge --json
    noosbridge --list openai

`--fail-within 30` ends with 1 when your code uses something that has stopped or stops within 30 days. Tests, comments and mere mentions are listed but never fail a job.

As a GitHub Action:

```yaml
on:
  pull_request:
  schedule: [{cron: "0 6 * * 1"}]
permissions: {contents: read}
jobs:
  departures:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v7
      - uses: Noosforge-Laboratory/noosbridge@v0
        with: {fail-within: 30}
```

### Your own AI company

    noosbridge company new docs
    noosbridge company try docs --look
    noosbridge company check
    noosbridge serve

The first command writes a company that keeps your documents right, the second one shows what it would work on today, and the third one lists what is still missing on GitHub. The last one opens the control panel. Nothing starts before you switch it on, and every change waits for your approval. There are templates for documents, for records of facts, for tasks from issues, for answers to issues and for small models. Read [A company for your project](docs/COMPANIES.md) first.

![The control panel with made-up data: a change that waits, with an answer to an issue that is sent only after a yes](docs/images/panel.png)

## Limits

- Finding nothing does not prove that nothing is used. A name can come from a database, an environment variable or a library.
- The record is young. A provider that is missing here may still stop something.
- 97 of the 349 entries cannot be recognised in code, for example account settings. `--list` shows them.
- A quote proves that the words are on the page, not that they were understood. Open the source before you plan work around a date.
- Pages that need a login or JavaScript cannot be read, so some providers are left out.
- Some pages of Tencent Cloud, Zendesk, QuickBooks and Shopline do not open on the computers of GitHub. The quotes of these 11 entries were found from a computer at home on 30 December 2026, and are not checked again every day.
- The rules that would let code go live without a person have had only half of their second security review, so that is switched off.
- `noosbridge company` is new. Its AI roles have not run for days on end yet, and only GitHub and Claude are supported.
- A company never answers an issue by itself: it drafts, and a person sends. Work on an issue from outside the team waits for a person.

## Documentation

| Document | Content |
|---|---|
| [The record](docs/SUNSETS.md) | The format of an entry, and how to add one |
| [A company for your project](docs/COMPANIES.md) | Set one up, try it, watch it, stop it |
| [The first company](company/README.md) | Roles, rules, and how to switch it on and off |
| [Checks](docs/CHECKS.md) | The scan on 22 open projects, project by project |
| [Customer notices](docs/NOTICES.md) | `check`, `serve`, `watch`, `openapi`, `scan` and the MCP server for AI apps |
| [Vendors in Vietnam](docs/VENDORS.md) | Add or correct a vendor (in Vietnamese) |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Contributing

The easiest start is a date: a provider you use has announced that something stops. It takes a few lines of YAML and no Python. Read [CONTRIBUTING.md](CONTRIBUTING.md), or [report it](https://github.com/Noosforge-Laboratory/noosbridge/issues/new/choose) and let the company do the rest.

## Security

Please do not open a public issue for a security problem. Read the [security policy](https://github.com/Noosforge-Laboratory/.github/blob/main/SECURITY.md).

## License

[Apache-2.0](LICENSE). Names of providers belong to their owners. NoosBridge is not connected to them.

---

<p align="center"><sub>Built by <b><a href="https://github.com/Noosforge-Laboratory">Noosforge</a></b> · <a href="#top">Back to top ↑</a></sub></p>
