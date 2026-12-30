# Contributing

**The easiest first contribution is a date.** If a provider you use has announced that something stops, add it to the open record. It is a few lines of YAML with the provider's own words, and [docs/SUNSETS.md](docs/SUNSETS.md) explains it. No Python needed. A program opens the page and checks the quote, so a review takes minutes.

You can also add a vendor used in Vietnam to `noosbridge/data/vendors`. [docs/VENDORS.md](docs/VENDORS.md) explains it, in Vietnamese.

For code:

1. Install [uv](https://docs.astral.sh/uv/), then run `uv sync --extra mcp` and `uv run pytest`.
2. Python 3.11 or newer. PyYAML is the only required dependency, and `mcp` is optional. The web page is plain JavaScript with no build step.
3. A verdict comes from a rule that a person can check. When the data is not clear, the answer is "thiếu dữ liệu" (missing data), never a guess. A missed customer is the worst mistake this tool can make.
4. `noosbridge sunsets`, the website and the record speak English first, with Vietnamese beside it. The other commands speak Vietnamese for now.
5. A false alarm in `sunsets` costs more than a missing entry. Every new pattern needs a test that shows what it must not match.

Never put real customer lists, keys or a partner's private documents in tests, issues or screenshots. Read the [Noosforge guide](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.md) for how pull requests work. Contributions are licensed under Apache-2.0.
