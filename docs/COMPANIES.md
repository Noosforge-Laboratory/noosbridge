# A company for your project

A company is a few files in your repository. A check says what is wrong. One AI role makes it better, a second one doubts the result, and fixed rules decide what you have to see. It runs on GitHub Actions with your own Claude plan.

This part is new in version 0.4. The steps without AI run on GitHub in every test run of this project. The AI roles were tried with a stand-in, not yet for days on end, so begin with a project where a mistake is cheap.

## Make one

You need a Git repository, Python 3.11 or newer and [GitHub's command line](https://cli.github.com). To try a day on your machine you also need [Claude Code](https://code.claude.com/docs/en/setup).

```
uv tool install git+https://github.com/Noosforge-Laboratory/noosbridge
cd your-project
noosbridge company new docs
noosbridge company try docs --look
noosbridge company try docs
noosbridge company check
```

- `new` writes the files. Nothing is sent anywhere.
- `try --look` runs only the check. `try` plays a whole day in a copy: it shows the change, what the reviewer says, and whether you would have to decide. It uses your Claude plan and publishes nothing. The roles see only files that Git keeps, and new ones in the places where they may work.
- `check` looks at your repository on GitHub and lists what is missing, each with the command that closes the gap. It changes nothing.

## The templates

| Template | What it does | What proves a change |
|---|---|---|
| `docs` | Keeps documents right: dead and moved links, files and options that no longer exist, translations with missing parts | The check finds fewer problems and no new one |
| `record` | Keeps facts from public pages, each with the words that prove it | Every quote is found again on its page |
| `tasks` | Does what you write in issues with the label `company: tasks` | Nothing can, so you approve every change |

One company can have several lines of work: run `new` again with another template. For your own check, change `check` in `company/company.yaml` to any command that ends with 0 when nothing is wrong, and with 1 after printing one problem per line. After a change of that file run `noosbridge company sync`.

If your check needs programs of its own, install them in `.github/actions/company-setup/action.yml` and run `sync`. That step runs only in the jobs that know no secrets.

## One day

| Step | What happens | What it may do |
|---|---|---|
| look | Runs your check and picks up to ten problems | Read |
| write | An AI role edits files. No shell, no web | Read, knows the token of your Claude plan |
| prove | Runs your check again with the change | Read |
| review | A second AI role looks for mistakes, without the reasons of the first | Read, knows the token of your Claude plan |
| publish | Fixed rules open a pull request, and merge it if you allowed that. No AI, and no code of your project | Write |

A problem gets one try. What was not solved goes on a list in an issue, and is left alone until you close that issue. A change that you close is not offered again. While a change waits for you, that line of work does not start another one.

## What waits for you

Everything, until you write `alone: true` for a line. Then words and data go live by themselves when the check, the reviewer and the rules agree. These still wait: code and settings, new web addresses, new lines in blocks of code, deleted files, and changes that are large or remove much. A change to the company itself, to workflows, scripts or hidden files is refused.

A task is worked on only when the owner, a member of the organization or a collaborator wrote it. A label on the issue of a stranger does nothing.

With `tests: tests.yml` a line also starts your own workflow on the change, before you have seen it. Name one that uses no secrets.

## Watch it, stop it

    noosbridge company status
    gh variable set COMPANY --body off

The first command shows the last runs, what waits for you and what could not be solved. The second one stops all lines. For a trial, set the variable `COMPANY_UNTIL` to the last day, such as `2027-01-31`. The company also rests by itself when 75% of the weekly limit of your plan is used; `limits` in `company/company.yaml` changes that.

## From another AI app

The [MCP server](NOTICES.md) has two tools for this. `company_status` tells how a company is doing. `draft_company_task` writes a task to a file on your machine. You read it and give it to the company yourself:

    noosbridge company task company-work/tasks/NAME.md

No tool approves a change or switches a company on or off.

## Limits

- Only Claude works in the roles for now, and only GitHub runs a company.
- Private repositories use up the minutes of your GitHub plan. Public ones run for free.
- A check proves only what it looks at. `docs` does not know whether a sentence is true.
- Pages that need a login or JavaScript cannot be read by `docs` and `record`.
- Texts from pages and issues can try to steer a role. The roles cannot send anything, and the rules do not listen to them, but read a change before you approve it.
