# How well does the scan work?

On 30 December 2026 we ran `noosbridge` on 22 well-known open projects. A project is only read, never built or run. "In code" is what can fail a job. Tests, comments and mere mentions, such as a table of prices, are listed apart.

| Project, at the commit we read | Files | In code | Tests, comments, mentions |
|---|---|---|---|
| [Aider-AI/aider](https://github.com/Aider-AI/aider/tree/5dc9490bb) | 344 | 68 | 115 |
| [apache/airflow](https://github.com/apache/airflow/tree/49d0df005) | 12,871 | 28 | 112 |
| [calcom/cal.com](https://github.com/calcom/cal.com/tree/f54cedca2) | 6,192 | 0 | 0 |
| [chatwoot/chatwoot](https://github.com/chatwoot/chatwoot/tree/efb09ab1b) | 10,203 | 17 | 60 |
| [danny-avila/LibreChat](https://github.com/danny-avila/LibreChat/tree/1587bdc62) | 12,346 | 14 | 1107 |
| [discourse/discourse](https://github.com/discourse/discourse/tree/9f03a419f) | 28,524 | 5 | 54 |
| [django/django](https://github.com/django/django/tree/f0c531893) | 3,601 | 1 | 0 |
| [expressjs/express](https://github.com/expressjs/express/tree/2b4068713) | 207 | 0 | 0 |
| [facebook/react](https://github.com/facebook/react/tree/599f5cd01) | 5,093 | 2 | 0 |
| [huggingface/transformers](https://github.com/huggingface/transformers/tree/312d00aad) | 5,595 | 69 | 4 |
| [langchain-ai/langchain](https://github.com/langchain-ai/langchain/tree/637122efe) | 2,952 | 1 | 263 |
| [langgenius/dify](https://github.com/langgenius/dify/tree/b55c8e4a1) | 17,641 | 26 | 127 |
| [laravel/laravel](https://github.com/laravel/laravel/tree/a61022aaf) | 60 | 0 | 0 |
| [mautic/mautic](https://github.com/mautic/mautic/tree/ac20260ce) | 6,671 | 0 | 0 |
| [medusajs/medusa](https://github.com/medusajs/medusa/tree/850b5a455) | 24,491 | 2 | 2 |
| [open-webui/open-webui](https://github.com/open-webui/open-webui/tree/8f8ff29b4) | 1,713 | 11 | 1 |
| [pallets/flask](https://github.com/pallets/flask/tree/49943b5a9) | 133 | 0 | 0 |
| [psf/requests](https://github.com/psf/requests/tree/c184a0aa7) | 88 | 0 | 1 |
| [rclone/rclone](https://github.com/rclone/rclone/tree/b4c8d8d09) | 2,085 | 0 | 0 |
| [saleor/saleor](https://github.com/saleor/saleor/tree/30e96205b) | 4,634 | 1 | 1 |
| [supabase/supabase](https://github.com/supabase/supabase/tree/fc33e71dc) | 10,883 | 5 | 4 |
| [woocommerce/woocommerce](https://github.com/woocommerce/woocommerce/tree/c8408444c) | 13,819 | 2 | 7 |
| **Together** | **170,146** | **252** | **1858** |

We looked at the places in code by hand. About ten of them are not a use, for example a name in a table that our rules did not recognise, or old data. They are why the scan can still raise a false alarm.

This says nothing about what the scan misses. We do not know every use in these projects. What it cannot see by design is listed in [The record](SUNSETS.md#what-the-scan-does-not-see-yet).

Do it again for one project:

    git clone --depth 1 https://github.com/Aider-AI/aider
    uvx --from git+https://github.com/Noosforge-Laboratory/noosbridge noosbridge aider --json

[company/bench.py](../company/bench.py) compares eight of these projects before and after every change that the engineer role makes.
