# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org).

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
