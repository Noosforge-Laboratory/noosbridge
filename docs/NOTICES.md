# Which customers does a change affect?

[Tiếng Việt](NOTICES.vi.md)

For a team that looks after many customers: match a partner's notice against your customer list, with a reason for every answer. It runs on your computer. These commands speak Vietnamese for now, and they were tested with made-up customer lists only.

![The web page: a notice on the left, affected customers with reasons on the right](images/web-1280.png)

The notice in the picture is real: [Casso's documentation](https://flow.casso.vn/docs/) says Open API V2 can be used until 30/06/2027. The customers are made up.

| Command | What it does |
|---|---|
| **`check`** | Sorts customers into affected, not affected and **missing data**, with the reason and the line in your file. Writes an HTML report and a CSV |
| **`serve`** | The same in the browser, without writing YAML. Only this computer can open it |
| **`watch`** | Visits the partners' public documentation and change logs, and shows what is new since last time |
| **`openapi`** | Compares two OpenAPI or Swagger files and lists what breaks existing clients |
| **`scan`** | Finds which of your projects call a partner's API, and which calls a change breaks |
| **`mcp`** | Lets an AI app on your computer, such as Claude Code, read a notice, draft it for you and run the check |

It comes with a [directory of vendors](../noosbridge/data/vendors) used in Vietnam: platforms, carriers, payment gateways and e-invoice providers, with their other names, documentation and API hosts. Links were opened by us, and each file has the date.

**It does not guess.** A misspelt name, an unknown name or an empty cell goes to "missing data", never to "not affected". An AI app can draft the notice for you, but it never decides who is affected. Fixed rules do that.

```mermaid
flowchart LR
  pages["Partners' public pages"] --> watch
  watch -- "draft notice" --> person["You complete and confirm it"]
  pages --> ai["Your AI app, through mcp"]
  mail["Saved email"] --> ai
  ai -- "draft with quotes" --> person
  person --> notice["Notice (YAML)"]
  notice --> check["check / serve"]
  csv["Customer list (CSV)"] --> check
  vendors[("Vendor directory")] --> check
  check --> report["Report: who, why, by when"]
  specs["Two OpenAPI files"] --> openapi
  openapi -- "list of changes" --> scan
  code["Your projects"] --> scan
  vendors --> scan
```


To start, run `noosbridge serve` and press **Mở dữ liệu mẫu** to load the sample.

## Check a customer list

**1. Describe the notice.** Copy [examples/thong-bao.yaml](../examples/thong-bao.yaml). The part that decides is `match`:

```yaml
match:
  payment: Casso
  api_version: V2
```

**2. Export the customer list** as CSV, one row for each connection. Use customer codes. Leave out names, phone numbers and keys. A file with an obvious key or password is refused, but do not rely on that.

```csv
Mã khách,Cổng thanh toán,Phiên bản API,Trạng thái
KH001,Casso,V2,Đang dùng
KH002,Casso,V3,Đang dùng
```

**3. Check.**

    noosbridge check --notice thong-bao.yaml --customers khach.csv

The report goes to `ket-qua/`. If your column has another title, add `--column payment="Your title"`.

## Watch the partners' pages

    noosbridge watch --vendor nhanh-vn --vendor supership --drafts nhap/

The first run stores what the pages say now. Later runs show the lines that changed, each change once, and write a draft notice for you to complete. Exit codes: 0 nothing changed, 3 something changed, 4 a page could not be read, 2 wrong input.

## Find the affected projects

    noosbridge openapi cu.yaml moi.yaml --out thay-doi.json
    noosbridge scan khach-a/ khach-b/ --changes thay-doi.json

Only the host, path, file and line are printed, never your source code. There is a sample in [examples/openapi](../examples/openapi).

## Use it from an AI app

MCP is the standard that lets apps such as Claude call other programs. Install NoosBridge with its MCP part, and make a folder for your files:

    uv tool install --force "noosbridge[mcp] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    mkdir ~/noosbridge-data

For Claude Code:

    claude mcp add --scope user noosbridge -- noosbridge mcp --root ~/noosbridge-data

Other apps usually take a block like this. Write the full paths:

```json
{
  "mcpServers": {
    "noosbridge": {
      "command": "noosbridge",
      "args": ["mcp", "--root", "/home/me/noosbridge-data"]
    }
  }
}
```

Put the customer list in that folder, then ask: *"Casso is stopping an old API version. Read their page, draft the notice and check khach.csv."*

1. The app reads the partner's page, or an email you saved as `.txt`, `.html` or `.eml`, and saves a draft in `nhap/`.
2. Every item in the draft needs a word-for-word quote. NoosBridge looks for the quote in the source, and leaves the item out if the quote is not there or does not contain that name or date.
3. **You compare the draft with the original notice.** Open it in `noosbridge serve` and tick the box, or delete the `draft` line. Until then, the check refuses it.
4. The check runs. The app gets the numbers and the place of the report. It does not get customer codes, unless you add `--show-customers`. Spreadsheets, customer lists and reports are refused if the app asks to read or scan them.

A web page or an email can contain text that tries to steer the AI. So these tools open only pages in the vendor directory, read and write only in the folder you chose, run no commands and send nothing out.

## Limits

- The answer is only as good as your list. If the list is out of date, so is the report.
- A row must name the service that is really used. If a customer reaches a carrier through a hub such as a shipping aggregator, write the carrier.
- Many vendor files have no API host or no page to watch, because we found no public page to confirm it. No e-invoice provider in the directory has public API documentation that we could open.
- `watch` cannot read pages that need a login or JavaScript, and says so. It respects `robots.txt`.
- `openapi` covers common breaking changes and lists what it could not compare. [oasdiff](https://github.com/oasdiff/oasdiff) covers more.
- `scan` hides parts of a path that look like a key, but a short key can still show. Read the result before you share it.
- `scan` finding nothing does not prove that an API is unused. Hosts can come from a database, the environment or a vendor's library.
- With `mcp`, what the app reads goes to the company behind it: the notices, and from `scan` the project names, file names, line numbers and API paths.
- NoosBridge controls only its own tools. If your AI app can also read and edit files, it could open the customer list or delete the `draft` line by itself. NoosBridge tells it not to, but cannot stop it.
- A customer list saved as plain text is recognised by its column titles. Without a title row it looks like any other text, so do not keep one in that folder.
- A quote proves that the words are in the source, not that the draft understood them. Look hardest at the conditions: one too many can hide an affected customer.
- `mcp` was tried in Claude Code only.
- The web page was tried in Chromium only.
