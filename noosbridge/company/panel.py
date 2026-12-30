"""What the control panel in `noosbridge serve` asks and does. It uses the owner's own `gh`, keeps no token, and does only what a person clicked."""
import io
import json
import subprocess
import time
import zipfile
from pathlib import Path

from .. import InputError, watch
from . import config, hub, local, tools

MOST_DIFF = 300_000
FREE = ("clean", "unstable", "has_hooks")  # what GitHub itself would let through


def _store() -> Path:
    return watch.default_state().parent / "companies.json"


def folders() -> list[str]:
    """The companies this machine knows. Only these can be asked about."""
    try:
        found = json.loads(_store().read_text("utf-8"))
        return [x for x in found if isinstance(x, str)] if isinstance(found, list) else []
    except (OSError, ValueError):
        return []


def _keep(some: list[str]) -> None:
    path = _store()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps(some, ensure_ascii=False, indent=1), "utf-8")
    fresh.replace(path)


def remember(root: Path) -> None:
    if str(root) not in (known := folders()):
        try:
            _keep([*known, str(root)])
        except OSError:  # a list for comfort is no reason to fail
            pass


def no(meta: dict, vi: str, en: str) -> InputError:
    return InputError(vi if meta.get("lang") == "vi" else en)


def _root(meta: dict) -> Path:
    if meta.get("folder") not in folders():
        raise no(meta, "Công ty này không có trong danh sách của máy.", "This company is not on the list of this machine.")
    return Path(meta["folder"])


def _repo(meta: dict) -> str:
    if not (repo := local.repository(_root(meta))):
        raise no(meta, "Công ty này chưa ở trên GitHub. Trong thư mục của nó, chạy: noosbridge company check", "This company is not on GitHub yet. In its folder, run: noosbridge company check")
    return repo


def _do(meta: dict, *args: str) -> str:
    """A change on GitHub, or the reason why there was none, in the words of `gh`."""
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=90, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise no(meta, "Máy chưa có chương trình gh. Xem https://cli.github.com", "The program gh is missing. See https://cli.github.com") from None
    except subprocess.TimeoutExpired:
        raise no(meta, "GitHub không trả lời kịp. Hãy xem trên GitHub trước khi thử lại.", "GitHub did not answer in time. Look there before you try again.") from None
    if done.returncode:
        raise no(meta, f"GitHub không nhận: {done.stderr.strip()[-400:]}", f"GitHub said no: {done.stderr.strip()[-400:]}")
    return done.stdout


# --- What the page asks ---

def companies(meta: dict) -> dict:
    out = []
    for folder in folders():
        try:
            c = config.load(Path(folder))
            out.append({"folder": folder, "name": c.name, "mission": c.mission, "repository": local.repository(Path(folder))})
        except (InputError, OSError) as e:
            out.append({"folder": folder, "name": Path(folder).name, "error": str(e)})
    return {"companies": out}


def add(meta: dict) -> dict:
    root = Path(str(meta.get("folder") or "").strip()).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise no(meta, "Ghi đường dẫn đầy đủ của một thư mục có thật.", "Write the whole path of a folder that is there.")
    if not (root / config.FILE).is_file():
        raise no(meta, f"Thư mục này không có {config.FILE}. Dựng công ty bằng lệnh: noosbridge company new docs", f"There is no {config.FILE} in it. Make a company with: noosbridge company new docs")
    config.load(root)
    remember(root.resolve())
    return companies(meta)


def forget(meta: dict) -> dict:
    """Only from the list. The files and GitHub stay as they are."""
    _keep([x for x in folders() if x != meta.get("folder")])
    return companies(meta)


def company(meta: dict) -> dict:
    return local.status(_root(meta))


def _change(meta: dict) -> tuple[str, dict]:
    repo, number = _repo(meta), meta.get("number")
    if type(number) is not int:
        raise no(meta, "Không có thay đổi này.", "There is no such change.")
    found = local._gh("pr", "view", str(number), "--repo", repo, "--json", "number,title,url,body,state,headRefName,headRefOid,isCrossRepository,createdAt,additions,deletions,changedFiles,statusCheckRollup,files")
    if not isinstance(found, dict) or not found["headRefName"].startswith("company/") or found["isCrossRepository"]:
        raise no(meta, "Công ty này không có thay đổi đó.", "There is no such change of this company.")
    return repo, found


def change(meta: dict) -> dict:
    """A change as a person has to see it before a decision."""
    repo, found = _change(meta)
    diff = _do(meta, "pr", "diff", str(found["number"]), "--repo", repo)
    checks = [{"name": c.get("name") or c.get("context"), "state": (c.get("conclusion") or c.get("state") or c.get("status") or "").lower()} for c in found.pop("statusCheckRollup") or []]
    if found["headRefOid"] != _head(repo, found["number"]):
        raise no(meta, "Thay đổi này vừa được thay bằng bản mới. Hãy tải lại.", "The change was just replaced. Load it again.")
    calls = any(f["path"].startswith(tools.CALLS) for f in found.pop("files", None) or [])
    return {**found, "calls": calls, "diff": diff[:MOST_DIFF], "cut": len(diff) > MOST_DIFF, "checks": checks}


def _head(repo: str, number: int) -> str:
    return (local._gh("pr", "view", str(number), "--repo", repo, "--json", "headRefOid") or {}).get("headRefOid", "")


def decide(meta: dict) -> dict:
    """Merge or close exactly the change that was on the screen."""
    repo, found = _change(meta)
    if found["state"] != "OPEN":
        raise no(meta, "Thay đổi này đã có người quyết định rồi.", "Somebody has decided on this change already.")
    if found["headRefOid"] != meta.get("head"):
        raise no(meta, "Thay đổi này không còn giống bản bạn đã xem. Hãy tải lại và đọc lại.", "The change is not the one you saw. Load it again and read it.")
    number = str(found["number"])
    if meta.get("approve") is True:
        me = local._gh("api", "user") or {}
        if not me.get("id"):
            raise no(meta, "Không hỏi được GitHub bạn là ai. Hãy thử lại.", "GitHub did not say who you are. Try again.")
        # Without an address GitHub may write the private one of the account into the history of the project.
        address, words = f"{me['id']}+{me['login']}@users.noreply.github.com", f"Approved by a person.\n\n{hub.MARK}: {found['headRefName'].partition('/')[2]}"
        try:
            _do(meta, "pr", "merge", number, "--repo", repo, "--squash", "--delete-branch", "--match-head-commit", found["headRefOid"], "--subject", found["title"], "--body", words, "--author-email", address)
        except InputError as e:
            if "email" not in str(e).lower():
                raise
            _merge(meta, repo, found, f"{found['title']}\n\n{words}", me.get("name") or me["login"], address)
    elif meta.get("approve") is False:
        _do(meta, "pr", "close", number, "--repo", repo, "--delete-branch", "--comment", "A person decided against this. The company does not offer it again.")
    else:
        raise no(meta, "Duyệt hay từ chối?", "Yes or no?")
    return company(meta)


def _merge(meta: dict, repo: str, found: dict, words: str, name: str, address: str) -> None:
    """The same merge, made by hand. GitHub refuses the address without a mailbox for accounts that do not hide their own one, but takes it in a commit that is made this way."""
    number, head = found["number"], found["headRefOid"]
    for wait in (1, 2, 3, 4, 5, 6, 0):
        pr = local._gh("api", f"repos/{repo}/pulls/{number}") or {}
        state, base = pr.get("mergeable_state"), (pr.get("base") or {}).get("ref")
        now = ((local._gh("api", f"repos/{repo}/git/ref/heads/{base}") or {}).get("object") or {}).get("sha")
        tried = local._gh("api", f"repos/{repo}/git/commits/{pr.get('merge_commit_sha')}") or {}  # GitHub's own trial of this merge
        fits = bool(now) and [p["sha"] for p in tried.get("parents", [])] == [now, head]
        if state not in (None, "unknown") and (fits or state not in FREE):
            break
        time.sleep(wait)  # after a push GitHub makes its trial again, and shows the old one until then
    if state not in FREE:
        raise no(meta, f"GitHub chưa cho ghép thay đổi này ({state or 'không rõ'}). Hãy mở nó trên GitHub để xem lý do.", f"GitHub does not let this change through ({state or 'unknown'}). Open it there to see why.")
    if not fits:
        raise no(meta, "Nhánh chính hoặc thay đổi này vừa đổi. Hãy tải lại và đọc lại.", "The main branch or the change just moved. Load it again and read it.")
    made = json.loads(_do(meta, "api", "-X", "POST", f"repos/{repo}/git/commits", "-f", f"message={words}", "-f", f"tree={tried['tree']['sha']}", "-f", f"parents[]={now}", "-f", f"parents[]={head}",
                          *(x for who in ("author", "committer") for x in ("-f", f"{who}[name]={name}", "-f", f"{who}[email]={address}"))))["sha"]
    _do(meta, "api", "-X", "PATCH", f"repos/{repo}/git/refs/heads/{base}", "-f", f"sha={made}", "-F", "force=false")  # refused when the branch moved meanwhile
    for _ in range(10):  # GitHub needs a moment to see that the change is in
        if (local._gh("pr", "view", str(number), "--repo", repo, "--json", "state") or {}).get("state") == "MERGED":
            _do(meta, "api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/{found['headRefName']}")
            break
        time.sleep(1)


def switch(meta: dict) -> dict:
    if type(meta.get("on")) is not bool:
        raise no(meta, "Bật hay tắt?", "On or off?")
    _do(meta, "variable", "set", "COMPANY", "--repo", _repo(meta), "--body", "on" if meta["on"] else "off")
    return company(meta)


def usage(meta: dict) -> dict:
    """What the last day of every line took from the plan, as the roles wrote it down."""
    root = _root(meta)
    repo, out = _repo(meta), []
    found = local._gh("api", f"repos/{repo}/actions/artifacts?per_page=100") or {}
    names = {f"{x}-{step}" for x in config.load(root).work for step in ("write", "review")}
    for a in found.get("artifacts", []):
        if a["name"] in names and not a["expired"] and a["size_in_bytes"] < 5_000_000:
            names.discard(a["name"])  # the newest comes first
            try:
                done = subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{a['id']}/zip"], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
                with zipfile.ZipFile(io.BytesIO(done.stdout)) as z, z.open("usage.json") as f:
                    data = json.loads(f.read(20_000))
                used = data.get("used_after") or {}
                out.append({"role": str(data["role"])[:60], "day": str(data["day"])[:10], "minutes": float(data["minutes"]), "week": _part(used.get("seven_day")), "now": _part(used.get("five_hour"))})
            except (OSError, subprocess.TimeoutExpired, zipfile.BadZipFile, KeyError, ValueError, TypeError):
                continue  # a role that did not start leaves no numbers
    return {"usage": out}


def _part(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) else None


API = {"/api/companies": companies, "/api/company/add": add, "/api/company/forget": forget, "/api/company": company, "/api/company/change": change,
       "/api/company/decide": decide, "/api/company/switch": switch, "/api/company/usage": usage}
