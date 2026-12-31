# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

## [0.8.0] - 2026-12-31

### Added

- The website has a page for each date, such as [Gemini 2.5 Flash](https://noosforge-laboratory.github.io/noosbridge/google-gemini/gemini-2.5-flash/): when it ends, the quote, what to use instead, a file for your calendar and a check of your code. It also says when the same model ends elsewhere, because the maker and a cloud often set different dates. `url` in the JSON, the calendar and the feed lead there. The old links still work.

### Fixed

- The scan did not know `ubuntu-22.04-arm`, which stops together with `ubuntu-22.04` on 17 April 2027. The entry now also names the four days on which such jobs already fail as a warning. Dates with a doubled comma, as on that page, are read now.
- The title "OAuth redirect addresses that contain a # fragment" of GitHub was cut off at the #. A file of the record in which YAML would cut a text like that is refused now.

## [0.7.0] - 2026-12-31

### Added

- [Check your code](https://noosforge-laboratory.github.io/noosbridge/check/) on the website: name a public repository on GitHub, choose a folder or paste code or a list of names, and see which dates hit it, with the line, the replacement and the quote. The page runs the same scan as the command, on Python inside the browser. Your files stay on your computer, and the policy of the page lets the browser connect to nobody but the website and GitHub. In English and Vietnamese.
- The first model is on [Hugging Face](https://huggingface.co/noosforge/deprecation-notice-minilm), with its scores, its sources and its limits.

### Changed

- The first model knows more than one word for an end, such as "sunset" and "retired". On the updates of Azure somebody now reads 664 texts, before it was 690. On the pages of the providers it keeps 128 of 134 announcements with 46% less to read, before it was 28%, and all 134 with 30% less, before it was 10%. The daily work does not use it: a fixed rule there looks only at lines with a new date that is still ahead, and on 31 December it found one.
- `noosbridge company check` speaks of a newer version only when there is one.

### Fixed

- Nhanh.vn took the sentence about the end of its Open API v2.0 from one page. The record now quotes another page of theirs, with the same date.

## [0.6.1] - 2026-12-30

### Fixed

- Approving in the control panel failed with "Invalid email address" for accounts that do not hide their address on GitHub. The panel now makes the merge itself in that case, exactly of what was on the screen, and still keeps the private address out of the history. Found by pressing the button on a real pull request; refusing, switching on and switching off worked.

### Changed

- The first model also learns from the release notes of Google Cloud until 2025, with the marks that Google gave them. On the updates of Azure somebody now reads 690 texts instead of 1,281, before it was 786. On the pages of the daily work it is still not good enough to leave lines out. `model/pages.py` measures that.

## [0.6.0] - 2026-12-30

### Added

- A workshop for small models: `noosbridge company new model` and `noosbridge company model check`. It trains on texts with labels by people, measures on texts the model has not seen, and compares with a simple rule and with the published version. A better model goes to Hugging Face with its scores; one that is not better stays where it is. The job that trains knows no token.
- An AI role may only change the recipe of a model, in a pull request. The data, the goals and the rule belong to people, and the role sees no text of the tests.
- The first model of NoosBridge, in [model/](model): does a text announce that something stops? It learned from the change logs of 1,152 open projects. On 10,265 updates of Azure somebody reads 786 texts instead of 1,281 to see 95% of what a search for words finds. On the pages that NoosBridge reads every day it misses too much, so it is not used there.
- The training job runs in every test of this project, with a tiny model.

### Changed

- The parts that the jobs install are at least a week old when they are pinned.

## [0.5.0] - 2026-12-30

### Added

- A control panel in `noosbridge serve`: every company on this machine, what waits for you with its change, tests and reasons, the last runs and the used part of your Claude plan. Approve, refuse, switch on and switch off. In Vietnamese and English.
- Tools of other services for AI roles, through MCP. Tools that read answer at once. Tools that write or send only propose: the call waits in the pull request, and a job without AI makes it once after you merge. Tried with the servers of GitHub and Hugging Face.
- The template `answers`, which drafts answers to issues.

### Changed

- `noosbridge company check` and `status` also cover the tools of a company.

### Fixed

- A step of a company tries again when GitHub does not find the files of the step before it yet.

## [0.4.0] - 2026-12-30

### Added

- `noosbridge company`: a company of AI roles for your own repository. `new` writes it from a template (documents, a record of facts, or tasks from issues), `try` plays one day on your machine and publishes nothing, `check` lists what is missing on GitHub, `sync`, `status` and `task` do the rest.
- `noosbridge company docs`: finds dead and moved links, files, ports and options that no longer exist, and translations with missing parts. `noosbridge company record` finds quotes that are gone from their page.
- Two MCP tools: `company_status`, and `draft_company_task`, which writes a task for a person to read and hand over.
- A second company in this repository, made with `noosbridge company new docs`.

### Changed

- The engine that every company needs is now part of the package, in `noosbridge/company`. The numbers of the first company moved to `company/departures.yaml`.

## [0.3.0] - 2026-12-30

### Added

- `noosbridge` without a command: finds the APIs, versions, SDKs and AI models in a project that stop, with the day, the line, the replacement and the provider's own words. In English and Vietnamese, as text, JSON or GitHub annotations.
- A GitHub Action that does the same in a workflow.
- An open record of dates on which something stops, loses support or is replaced: 349 entries of 74 providers, each with a quote that a program finds again on the provider's page.
- The website API departures, with a calendar, RSS and JSON.
- The company: AI roles that keep the record and the code going, and the fixed rules that decide what is merged.

### Changed

- The README is about the record and the company. The commands for customer notices moved to `docs/NOTICES.md`.

## [0.2.0] - 2026-12-30

### Added

- `mcp`: an MCP server, so that an AI app on your computer can look up vendors, read a notice, save a draft, run the check, compare OpenAPI files and scan projects. Install it with the `mcp` extra.
- Drafts written by an AI app carry a `draft` line and a quote for each item. `check` and `serve` refuse them until a person confirms.

### Changed

- The report names the customer file that was checked, and any column chosen by hand.
- Python 3.11 is now the oldest version supported. Python 3.10 no longer gets security fixes.

## [0.1.0] - 2026-12-30

First version.

### Added

- `check`: match a partner's notice against a customer list, with an HTML report and a CSV.
- `serve`: the same in a local web page.
- `watch`: follow the public pages of vendors and draft a notice when they change.
- `openapi`: list the breaking changes between two OpenAPI or Swagger files.
- `scan`: find where projects call a vendor's API.
- A directory of vendors used in Vietnam.
