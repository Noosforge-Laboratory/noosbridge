# The open record of API sunsets

`noosbridge/data/sunsets/` holds one YAML file per provider. Each entry says what stops, on which day, and **which words on which page say so**. A program checks those words against the page, so nobody has to trust us.

## Add an entry

1. Find the page where the provider itself announces the date. News sites and blogs of other companies do not count.
2. See the page as the checker sees it:

       uv run python tools/sunsets.py read https://example.com/deprecations --dates

3. Write the entry in `noosbridge/data/sunsets/<provider>.yaml`.
4. Check it. This opens the page and looks for your quote and names:

       uv run python tools/sunsets.py check <provider>

5. Send a pull request.

## Format

```yaml
name: Anthropic
category: ai            # ai, payments, commerce, logistics, social, messaging, business, cloud, developer
homepage: https://www.anthropic.com
pages:                  # where the provider announces what will stop; we read them once a day
  - https://docs.claude.com/en/docs/about-claude/model-deprecations.md
sunsets:
  - id: claude-opus-4-1
    title: Claude Opus 4.1
    kind: model         # model, version, endpoint, api, sdk or feature
    date: 2026-08-05    # or 2026-08 when the provider gives only the month
    quote: "claude-opus-4-1-20250805 | Retired | June 5, 2026 | August 5, 2026"
    source: https://docs.claude.com/en/docs/about-claude/model-deprecations.md
    instead: claude-opus-4-8 # optional: only what the provider recommends
    find:               # optional: how it looks in source code
      tokens: [claude-opus-4-1-20250805, claude-opus-4-1]
    checked: 2026-12-30
```

| Field | Rule |
|---|---|
| `date` | The day the provider says it stops, retires or is removed. Leave out "not sooner than" dates and dates of the announcement itself |
| `quote` | Word for word, from one line of the page, with the date in it. **At most 14 words.** Take a table row or a short piece of the sentence |
| `title` | What stops, in English, so that it makes sense without the provider's name beside it |
| `effect` | What happens on that day. `stops` (the default): it no longer works or is removed. `unsupported`: the provider stops supporting it and does not say that calls fail. `replaced`: calls still get an answer, but from another version or model. When the provider's words leave a doubt between the first two, take `unsupported` |
| `gone` | A change log keeps only its newest items. When a quote has scrolled off and nothing suggests that the provider took it back, write the day you saw that. Checks then skip the entry, and the website says so |
| `note` | One short sentence, only when the date alone would mislead, for example "Requests move to the next version instead of failing" |
| `find.tokens` | Exact names. Each must be on the source page near the quote. No common words |
| `find.urls` | `api.example.com/v1/old`, `*.example.com/v1` or `/v1/old`. Matches that path and everything below it. `{}` stands for one path segment |
| `find.packages` | `npm:name`, `pypi:name`, `packagist:vendor/name`, `rubygems:name`, `maven:group:name`, `nuget:name`, `go:module/path`. Add a range when only some releases are concerned: `npm:name<3.2` or `npm:name>=2<3`. Leave it out when the whole package is retired. The name must be on the source page near the quote |
| `find.context` | Words that must also be in the same file, in any case. Needed for bare versions such as `2026-01` and for paths without a host. When a name stands in a written-out address, the host of that address must contain one of them |
| `find.unless` | Words that rule a file out, for example `openai.azure.com` when the date holds only for OpenAI itself |
| `source` | A page of the provider: on the host of `homepage` or `pages`, or below it. On hosts where anybody can write, such as GitHub or PyPI, the owner has to be the same too. If a page of the provider lies somewhere else, add it to `pages` |
| `ignore` | On the provider: pieces of dated lines on `pages` that have nothing to do with something stopping, so that the daily check stays quiet |

One entry is one thing that stops on one day. Ten models that stop on the same day with the same table are ten entries when they have different replacements, and one entry with ten tokens when they do not.

**A wrong alarm costs more than a missing entry.** If a pattern would also match code that has nothing to do with the provider, leave `find` out. The entry still appears on the website.

If a page needs a login or JavaScript, look for a plain version first: many documentation sites serve the same page with `.md` or `.md.txt` at the end. Compare the dates with the normal page, because these copies can be old: Google Cloud's were in December 2026. If there is none, leave the entry out. We do not work around pages that refuse automated reading.

## Every day

A GitHub Action opens every source page again and looks for quotes that are gone and dates that nobody has recorded. While the [company](../company/README.md) is switched on, its data role works on them. Otherwise an issue lists them for a person.

## What the scan does not see yet

Good tasks for a first pull request, and the list the planner of the [company](../company/README.md) starts from:

- A method after a dot, such as `client.files.upload(...)`. Only the written-out name or address counts.
- A path that stops while the longer paths below it stay. An entry cannot say "exactly this path".
- A range of pre-releases such as `0.0.1-beta.13` to `0.0.1-beta.23`. Only the versions written in the entry are found.
- A host in one variable and the path in another, unless the entry also has the bare path.
- Versions kept in Gradle variables, and libraries loaded with a `<script>` from a CDN.
- In a file that uses both OpenAI and Azure OpenAI, which of the two a model name belongs to.
- In `setup.py`, a list put together from pieces.
