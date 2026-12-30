# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

## [0.3.0] - 2026-12-30

### Added

- `noosbridge` without a command: finds the APIs, versions, SDKs and AI models in a project that stop, with the day, the line, the replacement and the provider's own words. In English and Vietnamese, as text, JSON or GitHub annotations.
- A GitHub Action that does the same in a workflow.
- An open record of dates on which something stops, loses support or is replaced: 339 entries of 74 providers, each with a quote that a program finds again on the provider's page.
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
