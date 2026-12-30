# The first model: is it going to stop?

It reads a short text and says whether it announces that something stops. It is made with the [workshop for small models](../docs/COMPANIES.md#a-small-model-of-your-own) of NoosBridge.

**It is not used in the daily work of NoosBridge.** It sorts announcements well, but on the pages that NoosBridge reads every day it still misses too much. See below.

## What it learned from

35,777 lines from the change logs of 1,152 open projects with the licenses MIT, Apache-2.0 and BSD-3-Clause. The authors put each line under a heading such as Removed, Deprecated, Added or Fixed, and the heading is the label. [projects.txt](projects.txt) has every project with the commit and the license. No text and no label comes from an AI.

## Scores

Measured on 30 December 2026, on texts that it had not seen. A search for words such as "retire" or "end of support" finds candidates, and the model puts the surest first. How many texts does somebody read until 95% of the right ones among them are seen?

| Test | The search alone | With the model |
|---|---|---|
| 10,265 updates of Azure, marked by Microsoft | 1,281 texts, 49% right | 786 texts, 75% right |
| 1,608 release notes of Google Cloud, marked by Google | 125 texts, 41% right | 55 texts, 89% right |
| 9,200 lines from 300 other projects | 1,210 texts, 60% right | 860 texts, 80% right |

Three small base models were tried. The one in [recipe.yaml](recipe.yaml) is the smallest of them, with 23 million parameters. `distilbert/distilroberta-base` is almost four times as big and reached 79%, 98% and 86%.

The marks are not perfect either. Of the 12 texts where the model was surest and Microsoft's mark said no, 10 read like the announcement of an end.

## Where it fails

On the same day it read 3,103 lines with such words from the pages of the providers in the record. With a limit that drops 22% of the lines, it also dropped 16 of the 134 announcements that the record quotes, for example "On January 11th, 2027, Firebase Dynamic Links will shut down". Change logs of open projects rarely sound like that, so it has not learned such sentences. The record was used only to measure this, and never for training, because AI roles chose its entries.

What would help is more text by people that sounds like a provider, with a label by the provider.

## Files

| File | Content |
|---|---|
| [model.yaml](model.yaml) | What is learned, the search it has to beat, the goals |
| [recipe.yaml](recipe.yaml) | How it learns. The only file here that an AI role may change |
| [data.py](data.py) | Reads the texts. They are not kept here |
| [collect.py](collect.py) | Renews projects.txt, by hand |
