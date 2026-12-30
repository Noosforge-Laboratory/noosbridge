import csv
import datetime as dt
import io
import json
import time
from pathlib import Path

import pytest

from noosbridge import InputError, customers, notice, report, rules
from noosbridge.cli import main

ROOT = Path(__file__).parent.parent
NOTICE = """
title: Thông báo thử
provider: SuperShip
deadline: 2027-01-01
match: {platform: Nhanh.vn, carrier: SuperShip}
actions: [Đổi cấu hình]
"""
HEADER = "Mã khách,Nền tảng,Hãng vận chuyển\n"


@pytest.fixture
def judge(tmp_path):
    def run(csv_text, notice_text=NOTICE, columns=None, encoding="utf-8"):
        (tmp_path / "n.yaml").write_text(notice_text, "utf-8")
        (tmp_path / "k.csv").write_bytes(csv_text.encode(encoding))
        n = notice.load(tmp_path / "n.yaml")
        return n, rules.review(n, customers.load(tmp_path / "k.csv", list(n.match), columns))
    return run


def verdicts(review):
    return {r.customer: r.verdict for r in review.results}


@pytest.mark.parametrize("platform, carrier, expected", [
    ("Nhanh.vn", "SuperShip", rules.AFFECTED),
    ("NHANH", "super ship", rules.AFFECTED),
    ("nhanh.vn", "GHTK; SuperShip", rules.AFFECTED),
    ("Nhanh.vn", "GHN", rules.CLEAR),
    ("Sapo", "SuperShip", rules.CLEAR),
    ("Sapo", "", rules.CLEAR),                    # nền tảng khác là đủ để loại
    ("Nhanh.vn", "", rules.UNKNOWN),
    ("Nhanh.vn", "N/A", rules.UNKNOWN),
    ("Nhanh.vn", "SupperShip", rules.UNKNOWN),    # gõ sai: không đoán
    ("Nhanh.vn", "không dùng SuperShip", rules.UNKNOWN),
    ("Nhanh.vn", "Hãng nhà", rules.UNKNOWN),      # tên lạ: không coi là an toàn
    ("Nhanh.vn; Sapo", "GHN; SuperShip", rules.UNKNOWN),  # không rõ cặp nào
    ("Nhanh.vn; Sapo", "SuperShip", rules.AFFECTED),
])
def test_one_connection(judge, platform, carrier, expected):
    _, review = judge(f'{HEADER}A,"{platform}","{carrier}"\n')
    assert verdicts(review) == {"A": expected}


def test_conditions_must_hold_on_the_same_connection(judge):
    _, review = judge(HEADER + "A,Nhanh.vn,GHN\nA,Sapo,SuperShip\n")
    assert verdicts(review) == {"A": rules.CLEAR}


def test_worst_connection_decides(judge):
    _, review = judge(HEADER + "A,Nhanh.vn,GHN\na ,Nhanh.vn,SuperShip\n")
    assert verdicts(review) == {"A": rules.AFFECTED}
    assert review.results[0].lines == [3]
    assert any("coi là một khách" in w for w in review.warnings)


@pytest.mark.parametrize("target, written", [("Sapo FnB", "Sapo"), ("GHN Nặng", "Giao Hàng Nhanh"), ("Nhanh.vn API v2", "nhanh")])
def test_a_sub_product_leaves_the_parent_name_open(judge, target, written):
    text = NOTICE.replace("{platform: Nhanh.vn, carrier: SuperShip}", f"{{{'carrier' if 'GHN' in target else 'platform'}: {target}}}")
    rows = f"Mã khách,Nền tảng,ĐVVC\nA,{written},{written}\nB,KiotViet,GHTK\nC,{target},{target}\n"
    _, review = judge(rows, text)
    assert verdicts(review) == {"A": rules.UNKNOWN, "B": rules.CLEAR, "C": rules.AFFECTED}


def test_the_notice_can_settle_a_parent_name(judge):
    text = NOTICE.replace("platform: Nhanh.vn, carrier: SuperShip", "platform: Sapo FnB") + "names: {platform: {Sapo: [sapo]}}\n"
    _, review = judge(HEADER + "A,Sapo,\n", text)
    assert verdicts(review) == {"A": rules.CLEAR}


@pytest.mark.parametrize("column, target, written", [
    ("carrier", "Viettel", "Viettel Post"), ("carrier", "EMS", "EMS Việt Nam"), ("carrier", "DHL", "DHL Express"),
    ("carrier", "Tiết Kiệm", "GHTK"), ("carrier", "Supershp", "SuperShip"), ("carrier", "Giao Hàng Nhan", "GHN"),
    ("payment", "VNPT", "VNPT Pay"), ("platform", "MISA", "MISA eShop"),
])
def test_a_short_or_misspelt_target_clears_nobody_related(judge, column, target, written):
    text = NOTICE.replace("{platform: Nhanh.vn, carrier: SuperShip}", f"{{{column}: {target}}}")
    _, review = judge(f"Mã khách,{column}\nA,{written}\n", text)
    assert verdicts(review) == {"A": rules.UNKNOWN}
    assert any("chưa có trong danh bạ" in w for w in review.warnings)


def test_two_targets_in_one_string(judge):
    text = NOTICE.replace("{platform: Nhanh.vn, carrier: SuperShip}", '{carrier: "J&T, GHN"}')
    _, review = judge("Mã khách,ĐVVC\nA,J&T Express\nB,Giao Hàng Nhanh\nC,GHTK\n", text)
    assert verdicts(review) == {"A": rules.AFFECTED, "B": rules.AFFECTED, "C": rules.CLEAR}


def test_names_cannot_split_a_vendor(judge):
    with pytest.raises(InputError, match='"GHN" là Giao Hàng Nhanh'):
        judge(HEADER + "A,Nhanh.vn,GHN Express\n", NOTICE + "names: {carrier: {GHN nội thành: [GHN]}}\n")


@pytest.mark.parametrize("text", [
    "Mã khách,Nền tảng,ĐVVC,ĐVVC 2\nA,Nhanh.vn,GHN,SuperShip\n",                      # cột thứ hai cùng loại
    "Mã khách,Nền tảng,ĐVVC,Trạng thái,Ghi chú\nA,Nhanh.vn,GHN, SuperShip,Đang dùng\n",  # dòng lệch vì dấu phẩy
    "Mã khách,Nền tảng,ĐVVC,,\nA,Nhanh.vn,GHN, SuperShip,\n",
    "Mã khách,Nền tảng,ĐVVC\nA,Nhanh.vn,GHN\n,Nhanh.vn,SuperShip\n",                  # ô mã khách bị gộp
])
def test_the_name_sits_in_another_cell(judge, text):
    _, review = judge(text)
    assert verdicts(review)["A"] == rules.UNKNOWN


def test_a_solid_mismatch_stays_clear(judge):
    _, review = judge("Mã khách,Nền tảng,ĐVVC,Ghi chú\nA,Sapo,GHN,SuperShip\n")
    assert verdicts(review) == {"A": rules.CLEAR}


def test_unbalanced_quote_is_an_error(judge):
    with pytest.raises(InputError, match="CSV hỏng"):
        judge('Mã khách,Nền tảng,ĐVVC,Ghi chú\nA,Nhanh.vn,GHTK,"kho mới\nB,Nhanh.vn,SuperShip,\nC,Nhanh.vn,SuperShip,"ok"\n')


def test_similar_customer_codes_are_different_customers(judge):
    _, review = judge(HEADER + "KH1-1,Nhanh.vn,GHN\nKH11,Nhanh.vn,SuperShip\nShop Hồng,Nhanh.vn,GHN\nShop Hông,Nhanh.vn,SuperShip\n")
    assert verdicts(review) == {"KH1-1": rules.CLEAR, "KH11": rules.AFFECTED, "Shop Hồng": rules.CLEAR, "Shop Hông": rules.AFFECTED}


def test_yaml_does_not_change_versions(judge):
    text = NOTICE.replace("{platform: Nhanh.vn, carrier: SuperShip}", "{api_version: 2.10}") + "names: {api_version: {2.1: [v2.1], 2.10: [v2.10]}}\n"
    _, review = judge("Mã khách,Phiên bản API\nA,2.10\nB,2.1\nC,v2.10\n", text)
    assert verdicts(review) == {"A": rules.AFFECTED, "B": rules.CLEAR, "C": rules.AFFECTED}


@pytest.mark.parametrize("extra, message", [
    ("match: {carrier: GHN}\n", "match hai lần"),
    ("note: *x\n", "tham chiếu YAML"),
    ("note: " + "[" * 3000, "không phải YAML"),
])
def test_yaml_traps(judge, extra, message):
    with pytest.raises(InputError, match=message):
        judge(HEADER + "A,Nhanh.vn,GHN\n", NOTICE + extra)


def test_repeated_row_counts_once(judge):
    _, review = judge(HEADER + "A,Nhanh.vn,SuperShip\nA,Nhanh.vn,SuperShip\n")
    assert review.results[0].lines == [2]
    assert "Dòng 3 trùng hoàn toàn dòng 2" in review.warnings[0]


def test_rows_without_a_customer_code_stay_separate(judge):
    _, review = judge(HEADER + ",Nhanh.vn,SuperShip\n,Nhanh.vn,SuperShip\n,Sapo,GHN\n")
    assert [r.verdict for r in review.results] == [rules.UNKNOWN, rules.UNKNOWN, rules.CLEAR]


def test_unquoted_comma_is_not_trusted(judge):
    _, review = judge(HEADER + "A,Nhanh.vn,GHN, SuperShip\n")
    assert verdicts(review) == {"A": rules.UNKNOWN}


@pytest.mark.parametrize("status, expected", [("Đang dùng", rules.AFFECTED), ("Đã ngừng", rules.CLEAR), ("", rules.UNKNOWN)])
def test_status(judge, status, expected):
    _, review = judge(f"Mã khách,Nền tảng,ĐVVC,Trạng thái\nA,Nhanh.vn,SuperShip,{status}\n")
    assert verdicts(review) == {"A": expected}


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
@pytest.mark.parametrize("sep", [";", "\t"])
def test_excel_exports(judge, encoding, sep):
    _, review = judge((HEADER + "A,Nhanh.vn,SuperShip\n").replace(",", sep).replace("\n", "\r\n"), encoding=encoding)
    assert verdicts(review) == {"A": rules.AFFECTED}


def test_missing_column_and_override(judge):
    text = "Mã khách,Nền tảng,Giao bởi\nA,Nhanh.vn,SuperShip\n"
    with pytest.raises(InputError, match="thiếu cột Hãng vận chuyển.*Giao bởi"):
        judge(text)
    _, review = judge(text, columns={"carrier": "Giao bởi"})
    assert verdicts(review) == {"A": rules.AFFECTED}


def test_api_versions_keep_their_dots(judge):
    text = NOTICE.replace("{platform: Nhanh.vn, carrier: SuperShip}", "{platform: Nhanh.vn, api_version: 2.0}")
    text += "names: {api_version: {2.0: [v2], 3.0: [v3]}}\n"
    _, review = judge("Mã khách,Nền tảng,Phiên bản API\nA,Nhanh.vn,v2\nB,Nhanh.vn,3.0\nC,Nhanh.vn,20\n", text)
    assert verdicts(review) == {"A": rules.AFFECTED, "B": rules.CLEAR, "C": rules.UNKNOWN}


@pytest.mark.parametrize("bad", [
    "Mã khách,Nền tảng,Hãng vận chuyển,API key\nA,Nhanh.vn,GHN,bi-mat-123\n",
    "Mã khách,Nền tảng,Hãng vận chuyển,Ghi chú\nA,Nhanh.vn,GHN,sk-abcdefghijklmnop1234\n",
    "Mã khách,Nền tảng,Hãng vận chuyển,Khóa bí mật\nA,Nhanh.vn,GHN,bi-mat-123\n",
    "Mã khách,Nền tảng,Hãng vận chuyển,Ghi chú\nA,Nhanh.vn,GHN,https://shop:bi-mat-123@api.example.vn\n",
    "Mã khách,Nền tảng,Hãng vận chuyển,Ghi chú\nA,Nhanh.vn,GHN,shpat_abcdefghijklmnop1234\n",
    "Mã khách,Nền tảng,Hãng vận chuyển\nA,Nhanh.vn,bcdefabc-1234-1234-1234-abcdefabcdef\n",
    "A,Nhanh.vn,sk-abcdefghijklmnop1234\n",  # tệp không có dòng tiêu đề
])
def test_secrets_are_refused_and_not_repeated(judge, bad):
    with pytest.raises(InputError) as e:
        judge(bad)
    assert "bi-mat-123" not in str(e.value) and "abcdef" not in str(e.value)


@pytest.mark.parametrize("old, new, message", [
    ("deadline", "dealine", "mục lạ: dealine"),
    ("2027-01-01", "01/02/2027", "năm-tháng-ngày"),
    ("actions: [Đổi cấu hình]", "", "thiếu mục: actions"),
    ("carrier: SuperShip", "carrier: ", "match.carrier"),
])
def test_bad_notice(judge, old, new, message):
    with pytest.raises(InputError, match=message):
        judge(HEADER + "A,Nhanh.vn,GHN\n", NOTICE.replace(old, new))


@pytest.mark.parametrize("today, text", [("2026-12-30", "Còn 2 ngày"), ("2027-01-01", "Hạn là hôm nay"), ("2027-01-04", "Đã quá hạn 3 ngày")])
def test_deadline(judge, today, text):
    n, review = judge(HEADER + "A,Nhanh.vn,SuperShip\n")
    assert text in report.to_html(n, review, dt.date.fromisoformat(today))


def test_report_is_safe_to_open(judge):
    n, review = judge(HEADER + '"=HYPERLINK(1)",Nhanh.vn,SuperShip\n<script>x</script>,Nhanh.vn,<b>lạ</b>\n',
                      NOTICE + "source: javascript:alert(1)\n")
    page = report.to_html(n, review, dt.date(2026, 12, 30))
    assert "<script" not in page and "<b>lạ" not in page and "href=" not in page
    rows = list(csv.reader(io.StringIO(report.to_csv(n, review))))
    assert rows[1][0] == "'=HYPERLINK(1)"


def test_unknown_column_option(capsys):
    code = main(["check", "--notice", str(ROOT / "examples/thong-bao.yaml"), "--customers", str(ROOT / "examples/khach.csv"), "--column", "paymnt=X"])
    assert code == 2 and "paymnt" in capsys.readouterr().err


def test_an_id_in_an_unused_column_is_fine(judge):
    _, review = judge("Mã khách,Nền tảng,ĐVVC,ID\nA,Nhanh.vn,GHN,bcdefabc-1234-1234-1234-abcdefabcdef\n")
    assert verdicts(review) == {"A": rules.CLEAR}


@pytest.mark.parametrize("cell", ["=1+1", "KH1;=1+1", "x\n@SUM(1)", " -1"])
def test_no_formula_in_the_csv(cell):
    assert "'" in report._safe(cell)


def test_large_crafted_files_finish(judge):
    start = time.monotonic()
    judge(f"{HEADER.strip()},Ghi chú\nA,Nhanh.vn,GHN,{'eyJ' * 40000} x\n", NOTICE + "names: {carrier: {GHN: [" + ",".join(f"n{i}" for i in range(5000)) + "]}}\n")
    assert time.monotonic() - start < 5


def test_console_gets_no_control_codes(tmp_path, capsys):
    (tmp_path / "n.yaml").write_text(NOTICE.replace("title: Thông báo thử", 'title: "\\e[31mđỏ"'), "utf-8")
    (tmp_path / "k.csv").write_text(HEADER + "A\x1b]0;X\x07,Nhanh.vn,GHN\n" * 2, "utf-8")
    assert main(["check", "--notice", str(tmp_path / "n.yaml"), "--customers", str(tmp_path / "k.csv"), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "trùng hoàn toàn" in out and "\x1b" not in out and "\x07" not in out


def test_cli_on_the_example(tmp_path, capsys):
    args = ["check", "--notice", str(ROOT / "examples/thong-bao.yaml"), "--customers", str(ROOT / "examples/khach.csv")]
    assert main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"] == {rules.AFFECTED: 3, rules.UNKNOWN: 3, rules.CLEAR: 4}
    for folder in ("kq", "kq-2"):  # chạy lại không ghi đè báo cáo cũ
        assert main([*args, "--out", str(tmp_path / "kq")]) == 0
        assert {f.name for f in (tmp_path / folder).iterdir()} == {"bao-cao.html", "ket-qua.csv"}
    assert main([*args[:-1], str(tmp_path / "khong-co.csv")]) == 2
