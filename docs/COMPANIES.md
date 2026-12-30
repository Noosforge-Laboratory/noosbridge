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
| `answers` | Drafts an answer when you write "Draft an answer to issue 12" in an issue with the label `company: answers` | Nothing can, so each answer is sent only after your yes |
| `model` | Trains a small model on your texts, looks for a better recipe once a week, and publishes a better version on Hugging Face | It is measured on texts it has not seen |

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

## Tools of other services

A line of work can use tools of other services through [MCP](https://modelcontextprotocol.io). You name each tool in `company/company.yaml`:

```yaml
    tools:
      github:
        server: https://api.githubcopilot.com/mcp/x/issues
        token: GITHUB_TOKEN
        read: [issue_read, list_issues]
        propose: [add_issue_comment]
      huggingface:
        server: https://huggingface.co/mcp
        read: [hub_repo_details, hf_fs]
```

- A tool under `read` answers at once. The service has to declare that the tool only reads, otherwise the role does not start.
- A tool under `propose` does nothing at first. The call is written into the pull request, where you read every word of it. After you merge, a job without AI makes the call once. If it fails, nothing is tried again by itself.
- The role never holds a token. A program of NoosBridge stands between the role and the service, passes on only the tools you named, and writes down what was asked.
- `token` is the name of a secret on GitHub, never the token itself. `GITHUB_TOKEN` is there in every workflow, and after a merge it can only write to issues. For another service, store a token that can only read in the environment `company`, and one that may write in `company-tools`. `noosbridge company check` prints the commands.
- A question leaves your project. In a private repository, connect only services that you would show the project to.

To try such a line on your machine, install NoosBridge with its MCP part. `try` asks the services, but makes none of the proposed calls:

    uv tool install "noosbridge[mcp] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    GITHUB_TOKEN=$(gh auth token) noosbridge company try answers --task "Draft an answer to issue 12"

## A small model of your own

The template `model` is for a question with yes or no that you ask about many short texts: is this message a complaint, does this notice say that something ends? The model is small, learns on GitHub's computers without a graphics card, and answers on any laptop.

    noosbridge company new model

It writes a folder `model/`:

| File | What it says | Who changes it |
|---|---|---|
| `examples.csv` | Your texts, each with 1 for yes or 0 for no | People |
| `data.py` | Which texts are learned, and which are kept for the test | People |
| `model.yaml` | The simple rule you have today, the goals, and the name on Hugging Face | People |
| `recipe.yaml` | How the model learns | You, or an AI role in a pull request |

- The model has to beat your rule. The rule finds candidates, and the model puts the surest first. The score is how much of what you then read is right, while you miss at most 5% of what the rule found.
- A new version is published only when it beats the rule and also the version that is out there. Both read the same texts. The job that trains knows no token, and the job with the token runs no code of your project.
- Labels have to come from people or from fixed rules. The [terms of Anthropic](https://www.anthropic.com/legal/aup) forbid training a model on what Claude wrote or decided, unless Anthropic agreed to it, and other AI services have similar rules. That is why the AI roles see the numbers but never write or label a text.
- A role that tries many recipes will at some point fit the test by chance. Bring new texts for the test now and then.

To train on your machine, with about 1 GB of additional programs:

    uv tool install "noosbridge[model] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    noosbridge company model check model

To publish, write `hub: your-name/your-model` in `model.yaml`. `noosbridge company check` then prints how to store a token that may write to this one model.

## Watch it, stop it

    noosbridge serve
    noosbridge company status
    gh variable set COMPANY --body off

The first command opens NoosBridge in your browser. Under AI companies it lists every company you have used on this machine: what waits for you with its change, tests and reasons, the last runs, and how much of your Claude plan the roles used. You approve, refuse, switch on and switch off there. The page works only on this machine and with your own account of `gh`. What you approve is exactly what you saw: when the change is replaced meanwhile, the page asks you to read it again.

The second command shows the last runs, what waits for you and what could not be solved. The third one stops all lines. For a trial, set the variable `COMPANY_UNTIL` to the last day, such as `2027-01-31`. The company also rests by itself when 75% of the weekly limit of your plan is used; `limits` in `company/company.yaml` changes that.

## From another AI app

The [MCP server](NOTICES.md) has two tools for this. `company_status` tells how a company is doing. `draft_company_task` writes a task to a file on your machine. You read it and give it to the company yourself:

    noosbridge company task company-work/tasks/NAME.md

No tool approves a change or switches a company on or off.

## Limits

- Only Claude works in the roles for now, and only GitHub runs a company.
- Private repositories use up the minutes of your GitHub plan. Public ones run for free.
- A check proves only what it looks at. `docs` does not know whether a sentence is true.
- Pages that need a login or JavaScript cannot be read by `docs` and `record`.
- Texts from pages, issues and tools can try to steer a role. A role cannot send anything by itself, and the rules do not listen to such texts, but read a change and its calls before you approve them.
