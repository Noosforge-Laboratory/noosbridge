# The first model: is it going to stop?

It reads a short text and says whether it announces that something stops. It is made with the [workshop for small models](../docs/COMPANIES.md#a-small-model-of-your-own) of NoosBridge. You can use it from [Hugging Face](https://huggingface.co/noosforge/deprecation-notice-minilm).

**It is not used in the daily work of NoosBridge, because that work does not need it.** A fixed rule there looks only at lines with a new date that is still ahead. On 31 December 2026 it found one. The model is for a longer pile, such as the change log of a provider that nobody has read yet. See [where it fails](#where-it-fails) before you use it.

## What it learned from

49,906 texts by people, each with a label that people gave it:

- Lines from the change logs of 1,152 open projects with the licenses MIT, Apache-2.0 and BSD-3-Clause. The authors put each line under a heading such as Removed, Deprecated, Added or Fixed, and the heading is the label. [projects.txt](projects.txt) has every project with the commit and the license.
- Release notes of Google Cloud until 2025, by Google under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with the kind that Google gave each note.

Change logs say "removed" and "deprecated" all the time, and almost never "sunset" or "retired". So 3,244 of these texts are copies of a text about an end, in which [data.py](data.py) put another word for the end, from a short fixed list. The copy keeps the label of its author.

No label comes from an AI.

## Scores

Measured on 31 December 2026, on texts that it had not seen. A search for words such as "retire" or "end of support" finds candidates, and the model puts the surest first. How many texts does somebody read until 95% of the right ones among them are seen?

| Test | The search alone | With the model |
|---|---|---|
| 10,265 updates of Azure, marked by Microsoft | 1,281 texts, 49% right | 664 texts, 89% right |
| 2,599 release notes of Google Cloud from 2026, marked by Google | 196 texts, 40% right | 78 texts, 97% right |
| 9,200 lines from 300 other projects | 1,210 texts, 60% right | 856 texts, 81% right |

Nothing by Microsoft's update list was learned, so the first line says most about notices of a new provider. The marks are not perfect: "Speech-to-text REST API v3.0 will be retired by 31 March 2026" is not marked as a retirement.

The base model has 23 million parameters. In a first round, with change logs only, it needed 786 texts of Azure. `distilbert/distilroberta-base`, almost four times as big, needed 753. Better texts helped more than a bigger model: the notes of Google brought it to 690, and the other words for an end to 664. Trained again with two other random numbers, it needed 649 and 669.

## Where it fails

[pages.py](pages.py) measures on the pages of the providers in the record: about 3,100 lines with such words, and the 134 announcements among them that the record quotes.

| Announcements kept | Lines to read | Without the other words for an end |
|---|---|---|
| 121 of 134 | 58% less | 35% less |
| 128 of 134 | 46% less | 28% less |
| 132 of 134 | 39% less | 13% less |
| 134 of 134 | 30% less | 10% less |

With two other random numbers, keeping all 134 spared 22% and 25% of the lines. The limit for "all" was found on these same 134 announcements, so on new ones the model can still miss some. Let it put the surest lines first. Leave lines out only where a missed date does no harm.

It is least sure of sentences that say an end in other words, such as "will stop populating", and of a date that moves, such as "extending the retirement date". This test helped to choose the other words for an end, so its numbers are a little too good. The record was never used for training, because AI roles chose its entries.

## Files

| File | Content |
|---|---|
| [model.yaml](model.yaml) | What is learned, the search it has to beat, the goals |
| [recipe.yaml](recipe.yaml) | How it learns. The only file here that an AI role may change |
| [data.py](data.py) | Reads the texts. They are not kept here |
| [collect.py](collect.py) | Renews projects.txt, by hand |
| [pages.py](pages.py) | Measures on the pages of the providers in the record, by hand |
