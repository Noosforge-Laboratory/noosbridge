<a id="top"></a>

<div align="center">

<img src="noosbridge/data/web/icon.svg" alt="NoosBridge" width="96">

<h1>NoosBridge</h1>

<p><b>Nền tảng cho công ty do AI vận hành</b></p>

<p>Công ty đầu tiên trên nền tảng này tìm API, phiên bản và model AI sắp ngừng trong mã của bạn:<br>ngừng ngày nào, nằm ở dòng nào, kèm nguyên văn thông báo của hãng.</p>

<p>
<a href="https://github.com/Noosforge-Laboratory/noosbridge/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/Noosforge-Laboratory/noosbridge/tests.yml?branch=main&style=flat-square&label=tests" alt="Kiểm thử"></a>
<a href="https://noosforge-laboratory.github.io/noosbridge/"><img src="https://img.shields.io/badge/API_departures-live-FFD91C?style=flat-square" alt="Trang web: API departures"></a>
<img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 trở lên">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EAD33?style=flat-square" alt="Giấy phép: Apache-2.0"></a>
</p>

<p>
<a href="https://noosforge-laboratory.github.io/noosbridge/vi/check/"><b>Thử ngay trong trình duyệt</b></a> · <a href="https://noosforge-laboratory.github.io/noosbridge/vi/"><b>Trang web</b></a> · <a href="#cài-đặt"><b>Cài đặt</b></a> · <a href="#cách-dùng"><b>Cách dùng</b></a> · <a href="company/README.md"><b>Công ty AI</b></a> · <a href="README.md"><b>English</b></a>
</p>

</div>

---

    uvx --from git+https://github.com/Noosforge-Laboratory/noosbridge noosbridge

![Một lần chạy thật: tìm ra bốn mốc ngày trong một cửa hàng nhỏ, kèm dòng mã, thứ thay thế và câu trích](docs/images/demo.gif)

> **Trạng thái:** v0.8.0, còn ở giai đoạn đầu. Lệnh quét, bộ dữ liệu và trang web đã dùng được. Quét được [ngay trong trình duyệt](https://noosforge-laboratory.github.io/noosbridge/vi/check/), không phải cài gì. Điểm mới: [mỗi mốc ngày có một trang riêng](https://noosforge-laboratory.github.io/noosbridge/vi/openai/gpt-4o-gpt-4.1/), nói cả ngày ngừng của cùng mô hình đó ở nơi khác. Các vai AI đã làm xong và đã thử bằng vai đóng thế, bước tiếp theo là chạy thử trên GitHub. Trong lúc chờ, một lượt kiểm tra không dùng AI vẫn canh các ngày này mỗi ngày.

> **Tác giả:** Nguyễn Huỳnh Đăng Nhựt ([@nhdnhut](https://github.com/nhdnhut)). Phần lớn dự án do AI viết, theo [bộ quy tắc](company/README.md) nằm ngay trong kho mã này.

> **Vì sao làm**
>
> Hãng báo ngừng một API trên một trang chẳng mấy ai đọc, rồi vài tháng sau hệ thống hỏng giữa đêm. Ngày ngừng nào cũng công khai, nhưng nằm rải rác ở hàng trăm trang nhật ký thay đổi. Không ai muốn đọc chúng mỗi ngày. Một công ty gồm các AI thì đọc được, miễn là ngày nào cũng phải có bằng chứng.

## Tính năng

| | |
|---|---|
| **Một lệnh** | `noosbridge` đọc dự án của bạn, cho biết thứ gì đã ngừng, thứ gì sắp ngừng, bạn dùng nó ở đâu và nên thay bằng gì. Không có gì rời khỏi máy bạn |
| **Trong trình duyệt** | [Kiểm tra mã nguồn](https://noosforge-laboratory.github.io/noosbridge/vi/check/): nêu tên một kho mã công khai, chọn một thư mục hoặc dán một danh sách. Trang chạy đúng phép quét của lệnh, bằng Python ngay trong trình duyệt, và tệp của bạn ở lại máy bạn |
| **Trong CI** | GitHub Action đánh dấu đúng dòng trong pull request, và báo lỗi nếu bạn muốn |
| **Bộ dữ liệu mở** | 349 mốc ngày của 74 hãng, 230 mốc còn ở phía trước tính đến 30/12/2026: OpenAI, Anthropic, Google, AWS, Azure, Stripe, Shopify, Slack, Meta, GitHub, Kakao, LINE, và cả hãng ở Việt Nam như Casso, FPT AI, CareSoft |
| **Trang web** | [API departures](https://noosforge-laboratory.github.io/noosbridge/vi/), giống bảng giờ ở sân bay, có lịch, RSS và JSON |
| **Công ty gồm các AI** | Các vai AI đọc trang của hãng, ghi ngày, sửa lỗi, soát lỗi của nhau và tự tìm việc tiếp theo. Quy tắc cố định quyết định thứ gì được đăng: ngày mới thì tự đăng, còn mã nguồn hiện vẫn chờ người duyệt |
| **Công ty của riêng bạn** | `noosbridge company new` dựng một công ty trong kho mã của bạn: lệnh kiểm nói điều gì sai, một vai AI sửa, vai khác soi lại, và bạn duyệt. [Cách hoạt động](docs/COMPANIES.vi.md) |
| **Bảng điều khiển** | `noosbridge serve` cho xem mọi công ty trên máy bạn: việc chờ duyệt kèm thay đổi và bằng chứng, các lượt chạy gần nhất, phần gói Claude đã dùng. Duyệt, từ chối, tắt ngay ở đó |
| **Công cụ qua MCP** | Vai AI hỏi được GitHub, Hugging Face và dịch vụ khác. Thứ chúng muốn ghi hoặc gửi thì chờ bạn đồng ý, rồi một bước không có AI mới thực hiện |
| **Xưởng mô hình nhỏ** | Đưa vào văn bản do người gắn nhãn, nhận ra một mô hình nhỏ kèm bảng điểm. Nó chỉ được đăng lên Hugging Face khi thắng cách lọc đơn giản của bạn và thắng cả bản trước. [Mô hình đầu tiên của chúng tôi](https://huggingface.co/noosforge/deprecation-notice-minilm) tìm thông báo ngừng hỗ trợ. [Cách hoạt động](docs/COMPANIES.vi.md#mô-hình-nhỏ-của-riêng-bạn) |
| **Cho đội có nhiều khách** | [Rà thông báo của đối tác với danh sách khách](docs/NOTICES.vi.md), khách nào cũng có lý do |

**Ngày nào cũng có bằng chứng.** Mỗi mục có một câu trích ngắn từ chính trang của hãng. Một chương trình phải tìm lại được câu đó trước khi mục được đăng, và kiểm tra lại mỗi ngày nếu hãng cho đọc. Một AI không tham gia thu thập đã kiểm tra lại từ đầu 30 mục ngẫu nhiên: cả 30 ngày đều đúng, 7 mục có mẫu tìm hoặc ghi chú chưa tốt và đã được sửa.

**Báo động giả được coi là lỗi.** Chúng tôi chạy lệnh quét trên [22 dự án mở nổi tiếng](docs/CHECKS.md) với 170.000 tệp. Lệnh đánh dấu khoảng 250 chỗ là đang dùng trong mã. Chúng tôi đã xem lại: chỉ khoảng mười chỗ không phải, đó là tên nằm trong bảng hoặc dữ liệu cũ.

## Kiến trúc

```mermaid
flowchart LR
  pages["Trang của các hãng"] --> data["vai dữ liệu"]
  data -- "ngày + câu trích" --> check1["vai soát lỗi"]
  issues["Issue"] --> engineer["vai kỹ sư"]
  planner["vai lập kế hoạch"] --> issues
  engineer -- "mã + bài kiểm thử" --> check2["vai soát lỗi"]
  check1 --> rules{"Quy tắc cố định, không AI:<br>còn thấy câu trích? kiểm thử đạt?<br>không đụng vùng cấm?"}
  check2 --> rules
  rules -- "đạt" --> main[("Dữ liệu và mã")]
  rules -- "còn nghi ngờ" --> person["Con người"]
  main --> cli["noosbridge, trên máy bạn"]
  main --> action["GitHub Action"]
  main --> site["Trang web, lịch, JSON"]
  main -- "sau đó kiểm thử hỏng" --> back["Tự lùi lại"]
```

| Lớp | Cách làm |
|---|---|
| Dữ liệu | Mỗi hãng một tệp YAML trong [noosbridge/data/sunsets](noosbridge/data/sunsets) |
| Lệnh quét | Thư viện chuẩn của Python và PyYAML. Chỉ đọc tệp, không bao giờ chạy mã của bạn |
| Các công ty | GitHub Actions, [bộ máy chung](noosbridge/company) và [một tệp Python](company/engine.py) cho công ty đầu tiên. Các vai AI không có cửa sổ lệnh, không vào web, không giữ khóa GitHub |
| Trang web | HTML, CSS và JavaScript thuần trên GitHub Pages, dựng lại mỗi ngày |

## Cài đặt

Bạn cần Python 3.11 trở lên, và [uv](https://docs.astral.sh/uv/) hoặc pipx. Muốn thử một lần thì dùng lệnh ở đầu trang. Muốn cài hẳn:

    uv tool install git+https://github.com/Noosforge-Laboratory/noosbridge

## Cách dùng

    cd your-project
    noosbridge
    noosbridge --fail-within 30
    noosbridge --json
    noosbridge --list openai

`--fail-within 30` trả mã thoát 1 khi mã của bạn dùng thứ đã ngừng hoặc sẽ ngừng trong 30 ngày. Chỗ nằm trong bài kiểm thử, chú thích hoặc chỉ nhắc tên vẫn được liệt kê nhưng không làm hỏng lượt chạy. Máy đặt tiếng Việt thì kết quả cũng là tiếng Việt, hoặc thêm `--lang vi`.

Dùng như GitHub Action:

```yaml
on:
  pull_request:
  schedule: [{cron: "0 6 * * 1"}]
permissions: {contents: read}
jobs:
  departures:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v7
      - uses: Noosforge-Laboratory/noosbridge@v0
        with: {fail-within: 30}
```

### Công ty AI của riêng bạn

    noosbridge company new docs
    noosbridge company try docs --look
    noosbridge company check
    noosbridge serve

Lệnh đầu tạo một công ty giữ cho tài liệu của bạn luôn đúng, lệnh thứ hai cho xem hôm nay nó sẽ làm gì, lệnh thứ ba liệt kê những gì còn thiếu trên GitHub. Lệnh cuối mở bảng điều khiển. Bạn chưa bật thì chưa có gì chạy, và mọi thay đổi đều chờ bạn duyệt. Có sẵn mẫu cho tài liệu, cho bộ dữ kiện, cho việc giao qua issue, cho việc trả lời issue và cho mô hình nhỏ. Hãy đọc [Dựng công ty AI cho dự án của bạn](docs/COMPANIES.vi.md) trước.

![Bảng điều khiển với dữ liệu ví dụ: một thay đổi chờ duyệt, kèm câu trả lời issue chỉ được gửi sau khi đồng ý](docs/images/panel.vi.png)

## Giới hạn

- Không tìm thấy gì không có nghĩa là không dùng gì. Tên có thể nằm trong cơ sở dữ liệu, biến môi trường hoặc thư viện.
- Bộ dữ liệu còn mới. Hãng chưa có ở đây vẫn có thể ngừng thứ gì đó.
- 97 trong 349 mục không nhận ra được trong mã, ví dụ thiết lập của tài khoản. `--list` có liệt kê chúng.
- Câu trích chứng minh chữ đó có trên trang, không chứng minh là đã hiểu đúng. Hãy mở nguồn trước khi lên kế hoạch theo một ngày.
- Trang cần đăng nhập hoặc cần JavaScript thì không đọc được, nên thiếu một số hãng.
- Một số trang của Tencent Cloud, Zendesk, QuickBooks và Shopline không mở được từ máy của GitHub. Câu trích của 11 mục này được tìm lại từ một máy ở nhà ngày 30/12/2026, và không được kiểm tra lại mỗi ngày.
- Bộ quy tắc cho phép mã tự được đăng mới qua nửa vòng soát bảo mật thứ hai, nên phần đó đang tắt.
- `noosbridge company` còn mới. Các vai AI chưa chạy liên tục nhiều ngày, và hiện chỉ hỗ trợ GitHub và Claude.
- Công ty không bao giờ tự trả lời issue: nó chỉ soạn, còn người gửi. Việc do người ngoài đội báo thì phải chờ người duyệt.

## Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [Bộ dữ liệu](docs/SUNSETS.md) | Cấu trúc một mục và cách thêm (tiếng Anh) |
| [Dựng công ty cho dự án của bạn](docs/COMPANIES.vi.md) | Dựng, chạy thử, theo dõi và tắt |
| [Công ty đầu tiên](company/README.md) | Các vai, quy tắc, cách bật và tắt (tiếng Anh) |
| [Đo thử](docs/CHECKS.md) | Kết quả quét trên 22 dự án mở, theo từng dự án (tiếng Anh) |
| [Rà khách theo thông báo](docs/NOTICES.vi.md) | `check`, `serve`, `watch`, `openapi`, `scan` và máy chủ MCP cho ứng dụng AI |
| [Danh bạ nhà cung cấp](docs/VENDORS.md) | Thêm hoặc sửa một nhà cung cấp ở Việt Nam |
| [Nhật ký thay đổi](CHANGELOG.md) | Mỗi phiên bản có gì mới (tiếng Anh) |

## Đóng góp

Dễ nhất là góp một ngày: hãng bạn đang dùng vừa báo ngừng thứ gì đó. Chỉ cần vài dòng YAML, không cần biết Python. Đọc [CONTRIBUTING.md](CONTRIBUTING.md), hoặc [báo cho chúng tôi](https://github.com/Noosforge-Laboratory/noosbridge/issues/new/choose) rồi để công ty làm tiếp.

## Bảo mật

Vui lòng không mở issue công khai cho lỗi bảo mật. Đọc [chính sách bảo mật](https://github.com/Noosforge-Laboratory/.github/blob/main/SECURITY.md).

## Giấy phép

[Apache-2.0](LICENSE). Tên các hãng thuộc về chủ sở hữu của họ. NoosBridge không có liên kết với họ.

---

<p align="center"><sub>Thực hiện bởi <b><a href="https://github.com/Noosforge-Laboratory">Noosforge</a></b> · <a href="#top">Về đầu trang ↑</a></sub></p>
