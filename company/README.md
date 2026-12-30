# The company

NoosBridge is a platform for companies run by AI agents, and this is the first one: **API departures**. It keeps the [record of APIs that stop](../noosbridge/data/sunsets) and the scanner that reads it. AI roles do the work. Fixed rules, not an AI, decide what goes live.

For a company in your own project, use `noosbridge company new` and read [the guide](../docs/COMPANIES.md). A second, small company made that way keeps the documents of this repository right, drafts answers to issues and looks after [a small model](../model/README.md): [company.yaml](company.yaml).

## Who does what

| Role | When (UTC) | Work |
|---|---|---|
| `data` | every day, 22:13 | Looks at the providers' pages, records new dates, adds at most one provider from [candidates.yaml](candidates.yaml) |
| `data-reviewer` | after `data` | Checks each new entry against the page without knowing the reasons of `data` |
| `engineer` | Sunday to Wednesday, 22:43 | Does one issue, with a test. False alarms first, then wrong dates, bugs, what the owner chose, and ideas of the planner |
| `reviewer` | after `engineer` | Tries to break the change. The engineer gets one more round |
| `planner` | Sunday, 23:23 | Gives the engineer up to three tasks |
| `lead` | Sunday, 23:23 | Writes a report of one page for the owner, in Vietnamese |

Days with nothing worth doing have no commit.

New dates go live by themselves from the first day. Code waits for a person at first, because the review of the rules that would let it through is not finished. The owner changes that with `code_alone: true` in [departures.yaml](departures.yaml).

## What protects the project

- **No role can reach anything.** A role reads and edits files. It has no shell, no web and no GitHub token, and the job it runs in can only read the repository. The programs in that job come from the commit on `main`, not from the change.
- **A program decides.** [engine.py](engine.py) merges a change only when the tests pass on Linux and Windows, the reviewer found nothing, and [rules.py](rules.py) allows it. The rules are a list of what is allowed, not of what is forbidden. What they do not know waits for a person.
  - Refused: any change to `.github/`, `company/`, `action.yml`, `pyproject.toml`, or a settings file in any folder.
  - Waits for a person: the README, `site/`, `tools/`, the web server, the code that the publishing jobs run themselves, a new way to reach files, programs or the network, a new web address, a changed or removed line of a test, and code without a test.
- **An unjudged change is never run where a token is.** The publishing jobs read a change as text. They unpack and run nothing of it before the rules have answered, and a checksum ties what is merged to what was reviewed.
- **Every date is proven.** Before an entry goes live, a program finds its quote on the provider's page again.
- **Words of strangers never lead to a merge.** An issue from outside the team is worked on, but the result waits for a person. Texts from pages and issues are marked as material, not as instructions.
- **Mistakes are taken back.** Every day the tests run on `main`. If they fail, the newest code change of the company is reverted and the engineer rests for a week. A task that led to nothing gets a label and is not tried again until you remove it.
- **Users of the GitHub Action get code late on purpose.** The tag `v0` gets new dates at once, and new code only with a release, on Sundays and at least three days after it was merged. A change that is taken back reaches them at once.
- **It stops by itself.** The roles rest when 75% of the weekly limit of the owner's Claude plan is used. They cannot spend money, post anywhere or answer anybody.

What this does not protect against: a wrong answer that no test covers and the reviewer does not see. Please [report it](https://github.com/Noosforge-Laboratory/noosbridge/issues/new?template=wrong.yml).

## Files

| File | What it is |
|---|---|
| [departures.yaml](departures.yaml) | Mission, roles, models and limits |
| [company.yaml](company.yaml) | The company for the documents and for drafts of answers to issues, made with `noosbridge company new` |
| [roles/](roles) | What each role is told |
| [engine.py](engine.py) | Prepares the work, runs a role, asks the rules, merges. What every company needs is in [noosbridge/company](../noosbridge/company) |
| [rules.py](rules.py) | What may go live without a person |
| [requirements.txt](requirements.txt) | The one package the publishing jobs install, fixed by checksum. [requirements-tools.txt](requirements-tools.txt) is the same for lines with tools of other services |
| [bench.py](bench.py) | Compares the scan before and after a change on eight real projects |

## Switch it on

The owner does this once, as an administrator of the repository.

1. Create a token for your Claude plan and store it for the environment `company`. The token works for a year. Keep it out of files and chats:

       claude setup-token
       gh secret set CLAUDE_CODE_OAUTH_TOKEN --env company --repo OWNER/REPOSITORY

2. Let workflows open pull requests: in Settings, Actions, General, tick "Allow GitHub Actions to create and approve pull requests". The company never approves anything, but GitHub has one switch for both.
3. Set the variable `COMPANY` to `on`. For a trial, also set `COMPANY_UNTIL` to the last day, such as `2027-01-02`.

## Switch it off

    gh variable set COMPANY --body off --repo OWNER/REPOSITORY

Nothing starts after that. The daily check of the dates goes on without AI and opens an issue when a proof is gone.
