# The first model: is it going to stop?

It reads a short text and says whether it announces that something stops. It is made with the [workshop for small models](../docs/COMPANIES.md#a-small-model-of-your-own) of NoosBridge.

**It is not used in the daily work of NoosBridge.** It sorts announcements well, but on the pages that NoosBridge reads every day it still misses too much. See below.

## What it learned from

46,662 texts by people, each with a label that people gave it:

- Lines from the change logs of 1,152 open projects with the licenses MIT, Apache-2.0 and BSD-3-Clause. The authors put each line under a heading such as Removed, Deprecated, Added or Fixed, and the heading is the label. [projects.txt](projects.txt) has every project with the commit and the license.
- Release notes of Google Cloud until 2025, by Google under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with the kind that Google gave each note.

No text and no label comes from an AI.

## Scores

Measured on 30 December 2026, on texts that it had not seen. A search for words such as "retire" or "end of support" finds candidates, and the model puts the surest first. How many texts does somebody read until 95% of the right ones among them are seen?

| Test | The search alone | With the model |
|---|---|---|
| 10,265 updates of Azure, marked by Microsoft | 1,281 texts, 49% right | 690 texts, 86% right |
| 2,599 release notes of Google Cloud from 2026, marked by Google | 196 texts, 40% right | 77 texts, 99% right |
| 9,200 lines from 300 other projects | 1,210 texts, 60% right | 848 texts, 81% right |

Nothing by Microsoft's update list was learned, so the first line says most about notices of a new provider. The marks are not perfect: "Speech-to-text REST API v3.0 will be retired by 31 March 2026" is not marked as a retirement.

The base model has 23 million parameters. In a first round, with change logs only, it needed 786 texts of Azure. `distilbert/distilroberta-base`, almost four times as big, needed 753. Better texts helped more than a bigger model.

## Where it fails

[pages.py](pages.py) measures the daily work: 3,102 lines with such words from the pages of the providers in the record, and the 134 announcements among them that the record quotes.

| Announcements kept | Lines to read |
|---|---|
| 121 of 134 | 35% less |
| 128 of 134 | 28% less |
| 132 of 134 | 13% less |

A missed date is worse than a line read for nothing, so this is not enough to leave lines out. It is least sure of sentences that say "sunset", a word that its texts seldom use. The record was used only to measure this, and never for training, because AI roles chose its entries.

## Files

| File | Content |
|---|---|
| [model.yaml](model.yaml) | What is learned, the search it has to beat, the goals |
| [recipe.yaml](recipe.yaml) | How it learns. The only file here that an AI role may change |
| [data.py](data.py) | Reads the texts. They are not kept here |
| [collect.py](collect.py) | Renews projects.txt, by hand |
| [pages.py](pages.py) | Measures on the pages of the daily work, by hand |
