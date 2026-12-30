"""So tên: chuẩn hoá cách viết, rồi chỉ chấp nhận tên khớp hoàn toàn với danh bạ."""
import difflib
import re
import unicodedata

from . import InputError, vendors

VAGUE = {"", "khac", "khongro", "chuaro", "chuabiet", "null", "none", "na", "nan", "other", "unknown", "khong", "co", "x"}


def normalise(text) -> str:
    text = unicodedata.normalize("NFD", str(text).replace("đ", "d").replace("Đ", "D")).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"(?<=\d)\.(?=\d)", "\0", text)  # giữ dấu chấm trong số phiên bản: 2.0 khác 20
    return "".join(c for c in text if c.isalnum() or c == "\0").replace("\0", ".")


def slug(title: str) -> str:
    """Tên tệp từ tiêu đề: "Casso ngừng V2" -> casso-ngung-v2."""
    return "-".join(filter(None, map(normalise, re.split(r"[\W_]+", title))))[:60].strip("-")


def split_cell(cell: str) -> list[str]:
    """Một ô có thể ghi nhiều tên: "GHN; SuperShip", "GHN và SuperShip"."""
    if normalise(cell) in VAGUE:
        return []
    parts = re.split(r"[;,|/+\n]|\s+(?:và|and)\s+", cell)
    return [p.strip() for p in parts if p.strip()]


def _alike(a: str, b: str) -> bool:
    short, long = sorted((a, b), key=len)
    return len(short) > 2 and (short in long or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75)


class Directory:
    """Danh bạ của một cột: cách viết đã chuẩn hoá -> tên chuẩn."""

    def __init__(self, field: str, extra: dict[str, list[str]], targets: list[str]):
        self.by_alias: dict[str, str] = {}
        for canonical, aliases in vendors.names(field).items():
            for alias in [canonical, *aliases]:
                self.by_alias[normalise(alias)] = canonical
        own: dict[str, str] = {}
        for canonical, aliases in extra.items():
            canonical = self.by_alias.get(normalise(canonical), canonical)
            for alias in [canonical, *aliases]:
                key = normalise(alias)
                if (taken := self.by_alias.get(key, canonical)) != canonical:
                    raise InputError(f'Mục names.{field}: trong danh bạ, "{alias}" là {taken}, không phải "{canonical}". '
                                     f'Hãy ghi các tên này dưới {taken}, hoặc sửa tên trong tệp khách.')
                if own.setdefault(key, canonical) != canonical:
                    raise InputError(f'Mục names.{field}: "{alias}" được gán cho cả "{own[key]}" và "{canonical}".')
        self.by_alias.update(own)
        # Thông báo ghi "Sapo FnB" hay "Viettel" mà danh bạ chỉ có "Sapo", "Viettel Post" thì chưa thể nói là không liên quan.
        # Muốn khẳng định hai tên khác nhau, ghi tên trong danh bạ vào mục names của thông báo.
        self.new = {normalise(t): t for t in targets if normalise(t) not in self.by_alias}
        declared = set(own.values())
        self.related = {canonical: target for alias, canonical in self.by_alias.items() for key, target in self.new.items()
                        if canonical not in declared and _alike(alias, key)}
        self.targets = {self.by_alias.setdefault(normalise(t), t) for t in targets}

    def lookup(self, name: str) -> str | None:
        return self.by_alias.get(normalise(name))

    def resembles_target(self, name: str) -> str | None:
        """Chỉ dùng để viết lý do cho dễ hiểu, không dùng để kết luận."""
        key = normalise(name)
        for alias, canonical in self.by_alias.items():
            if canonical in self.targets and _alike(alias, key):
                return canonical
        return None

