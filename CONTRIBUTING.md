# Contributing

**The easiest first contribution is a vendor.** Each one is a small YAML file in `noosbridge/data/vendors`. [docs/VENDORS.md](docs/VENDORS.md) explains it, in Vietnamese. No Python needed.

For code:

1. Install [uv](https://docs.astral.sh/uv/), then run `uv sync --extra mcp` and `uv run pytest`.
2. Python 3.11 or newer. PyYAML is the only required dependency, and `mcp` is optional. The web page is plain JavaScript with no build step.
3. A verdict comes from a rule that a person can check. When the data is not clear, the answer is "thiếu dữ liệu" (missing data), never a guess. A missed customer is the worst mistake this tool can make.
4. Messages for users are in Vietnamese.

Never put real customer lists, keys or a partner's private documents in tests, issues or screenshots. Read the [Noosforge guide](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.md) for how pull requests work. Contributions are licensed under Apache-2.0.
