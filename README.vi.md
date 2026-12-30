<a id="top"></a>

<div align="center">

<img src="noosbridge/data/web/icon.svg" alt="NoosBridge" width="96">

<h1>NoosBridge</h1>

<p><b>Tìm khách hàng nào bị ảnh hưởng khi đối tác đổi hoặc ngừng API</b></p>

<p>Công cụ đối chiếu thông báo với danh sách khách và nêu lý do cho từng kết luận.<br>Chạy trên máy của bạn. Danh sách khách không rời khỏi máy, trừ khi bạn chọn cho ứng dụng AI xem.</p>

<p>
<img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 trở lên">
<img src="https://img.shields.io/badge/JavaScript-no_build-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="JavaScript, không cần build">
<a href="https://github.com/Noosforge-Laboratory/noosbridge/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/Noosforge-Laboratory/noosbridge/tests.yml?branch=main&style=flat-square&label=tests" alt="Kiểm thử"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EAD33?style=flat-square" alt="Giấy phép: Apache-2.0"></a>
</p>

<p>
<a href="#cài-đặt"><b>Cài đặt</b></a> · <a href="#cách-dùng"><b>Cách dùng</b></a> · <a href="#kiến-trúc"><b>Kiến trúc</b></a> · <a href="#tài-liệu"><b>Tài liệu</b></a> · <a href="README.md"><b>English</b></a>
</p>

</div>

---

> **Trạng thái:** v0.2.0, còn ở giai đoạn đầu. Đã thử với danh sách khách giả, chưa dùng với danh sách thật. Chương trình hiện chỉ có tiếng Việt.

> **Tác giả:** Nguyễn Huỳnh Đăng Nhựt ([@nhdnhut](https://github.com/nhdnhut))

> **Vì sao làm**
>
> Một đội nối cửa hàng với sàn bán hàng, hãng vận chuyển và cổng thanh toán có thể giữ hàng trăm khách. Khi một đối tác đổi API, phải có người dò xem ai đang dùng, dùng phiên bản nào và phải chuyển trước ngày nào. Đã có công cụ báo rằng API thay đổi. NoosBridge trả lời câu tiếp theo: khách nào?

![Giao diện web: thông báo bên trái, khách bị ảnh hưởng kèm lý do bên phải](docs/images/web-1280.png)

Thông báo trong ảnh là thật: [tài liệu của Casso](https://flow.casso.vn/docs/) ghi Open API V2 dùng đến 30/06/2027. Danh sách khách là giả.

## Tính năng

| Lệnh | Làm được gì |
|---|---|
| **`check`** | Chia khách thành ba nhóm: bị ảnh hưởng, không ảnh hưởng và **thiếu dữ liệu**, kèm lý do và số dòng trong tệp. Xuất báo cáo HTML và CSV |
| **`serve`** | Như trên nhưng trong trình duyệt, không cần viết YAML. Chỉ máy này mở được |
| **`watch`** | Xem tài liệu và nhật ký thay đổi công khai của đối tác, cho biết có gì mới so với lần trước |
| **`openapi`** | So hai tệp OpenAPI hoặc Swagger, liệt kê thay đổi làm hỏng phần mềm đang dùng |
| **`scan`** | Tìm dự án nào đang gọi API của đối tác, và chỗ gọi nào sẽ hỏng |
| **`mcp`** | Cho ứng dụng AI trên máy bạn, như Claude Code, đọc thông báo, soạn nháp và chạy lệnh rà |

Đi kèm là [danh bạ nhà cung cấp](noosbridge/data/vendors) thường dùng ở Việt Nam: sàn và phần mềm bán hàng, hãng vận chuyển, cổng thanh toán, hóa đơn điện tử. Mỗi tệp có tên gọi khác, link tài liệu, tên miền API và ngày chúng tôi mở link để kiểm tra.

**Công cụ không đoán.** Tên gõ sai, tên lạ hoặc ô trống đều vào nhóm "thiếu dữ liệu", không bao giờ vào nhóm "không ảnh hưởng". Ứng dụng AI có thể soạn nháp thông báo giúp bạn, nhưng không quyết định khách nào bị ảnh hưởng. Việc đó do quy tắc cố định làm.

## Kiến trúc

```mermaid
flowchart LR
  pages["Trang công khai của đối tác"] --> watch
  watch -- "thông báo nháp" --> person["Bạn điền nốt và xác nhận"]
  pages --> ai["Ứng dụng AI của bạn, qua mcp"]
  mail["Email đã lưu"] --> ai
  ai -- "bản nháp có câu trích" --> person
  person --> notice["Thông báo (YAML)"]
  notice --> check["check / serve"]
  csv["Danh sách khách (CSV)"] --> check
  vendors[("Danh bạ nhà cung cấp")] --> check
  check --> report["Báo cáo: ai, vì sao, hạn nào"]
  specs["Hai tệp OpenAPI"] --> openapi
  openapi -- "danh sách thay đổi" --> scan
  code["Các dự án của bạn"] --> scan
  vendors --> scan
```

| Lớp | Cách làm |
|---|---|
| Các lệnh | Thư viện chuẩn của Python, thêm PyYAML. Riêng `mcp` cần thư viện MCP chính thức |
| Giao diện web | HTML, CSS và JavaScript thuần, chạy ở 127.0.0.1 |
| Danh bạ | Mỗi nhà cung cấp một tệp YAML |
| Lưu trữ | Không lưu dữ liệu khách. `watch` và `mcp` giữ lại nội dung lần cuối của các trang công khai |

## Cài đặt

Cần Python 3.11 trở lên, và [uv](https://docs.astral.sh/uv/) hoặc pipx.

    uv tool install git+https://github.com/Noosforge-Laboratory/noosbridge
    noosbridge serve

Trang sẽ mở trong trình duyệt. Bấm **Mở dữ liệu mẫu** để xem thử.

## Cách dùng

**1. Ghi lại thông báo.** Chép tệp [examples/thong-bao.yaml](examples/thong-bao.yaml). Phần quyết định là `match`:

```yaml
match:
  payment: Casso
  api_version: V2
```

**2. Xuất danh sách khách** ra CSV, mỗi kết nối một dòng. Dùng mã khách, bỏ tên, số điện thoại và khóa API. Tệp có khóa hoặc mật khẩu dễ nhận ra sẽ bị từ chối, nhưng đừng trông vào đó.

```csv
Mã khách,Cổng thanh toán,Phiên bản API,Trạng thái
KH001,Casso,V2,Đang dùng
KH002,Casso,V3,Đang dùng
```

**3. Rà.**

    noosbridge check --notice thong-bao.yaml --customers khach.csv

Báo cáo nằm trong `ket-qua/`. Nếu cột của bạn có tiêu đề khác, thêm `--column payment="Tiêu đề của bạn"`.

### Theo dõi trang của đối tác

    noosbridge watch --vendor nhanh-vn --vendor supership --drafts nhap/

Lần đầu, công cụ lưu nội dung hiện tại. Các lần sau, nó cho xem những dòng đã đổi, mỗi thay đổi một lần, và viết sẵn thông báo nháp để bạn điền nốt. Mã thoát: 0 không đổi, 3 có thay đổi, 4 có trang không đọc được, 2 nhập sai.

### Tìm dự án bị ảnh hưởng

    noosbridge openapi cu.yaml moi.yaml --out thay-doi.json
    noosbridge scan khach-a/ khach-b/ --changes thay-doi.json

Lệnh chỉ in tên miền, đường dẫn, tệp và số dòng, không in mã nguồn của bạn. Có mẫu ở [examples/openapi](examples/openapi).

### Dùng từ ứng dụng AI

MCP là chuẩn để các ứng dụng như Claude gọi chương trình khác. Cài NoosBridge kèm phần MCP, rồi tạo một thư mục cho các tệp của bạn:

    uv tool install --force "noosbridge[mcp] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    mkdir ~/noosbridge-data

Với Claude Code:

    claude mcp add --scope user noosbridge -- noosbridge mcp --root ~/noosbridge-data

Ứng dụng khác thường nhận một đoạn như sau. Hãy ghi đường dẫn đầy đủ:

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

Bỏ danh sách khách vào thư mục đó, rồi nhờ: *"Casso sắp ngừng một bản API cũ. Đọc trang của họ, soạn thông báo rồi rà khach.csv giúp tôi."*

1. Ứng dụng đọc trang của đối tác, hoặc email bạn đã lưu thành `.txt`, `.html` hay `.eml`, rồi lưu bản nháp vào `nhap/`.
2. Mỗi mục trong bản nháp phải kèm câu trích nguyên văn. NoosBridge dò câu đó trong nguồn, và bỏ mục nào có câu trích không tồn tại hoặc không chứa đúng tên hay ngày đã ghi.
3. **Bạn so bản nháp với thông báo gốc.** Mở nó trong `noosbridge serve` rồi đánh dấu vào ô, hoặc xoá dòng `draft`. Chưa làm bước này thì lệnh rà sẽ từ chối.
4. Lệnh rà chạy. Ứng dụng nhận được số lượng và nơi lưu báo cáo. Nó không nhận mã khách, trừ khi bạn thêm `--show-customers`. Nếu nó đòi đọc hoặc quét bảng tính, danh sách khách hay báo cáo thì sẽ bị từ chối.

Trang web hay email có thể cài lời dụ AI. Vì vậy các công cụ này chỉ mở trang có trong danh bạ, chỉ đọc và ghi trong thư mục bạn chọn, không chạy lệnh và không gửi gì ra ngoài.

## Giới hạn

- Kết luận chỉ đúng khi danh sách khách đúng. Danh sách cũ thì báo cáo cũng cũ.
- Mỗi dòng phải ghi dịch vụ được dùng thật. Khách dùng hãng vận chuyển qua một cổng gom nhiều hãng thì hãy ghi tên hãng.
- Nhiều tệp trong danh bạ chưa có tên miền API hoặc trang để theo dõi, vì chúng tôi chưa tìm được trang công khai để xác nhận. Chưa nhà cung cấp hóa đơn điện tử nào trong danh bạ có tài liệu API công khai mà chúng tôi mở được.
- `watch` không đọc được trang cần đăng nhập hoặc cần JavaScript, và sẽ báo rõ. Lệnh này tuân theo `robots.txt`.
- `openapi` xét các thay đổi thường gặp và liệt kê phần chưa so được. [oasdiff](https://github.com/oasdiff/oasdiff) đầy đủ hơn.
- `scan` che các đoạn đường dẫn giống khóa, nhưng khóa ngắn vẫn có thể lọt. Hãy đọc kết quả trước khi gửi cho người khác.
- `scan` không tìm thấy gì không có nghĩa là API không được dùng. Tên miền có thể nằm trong cơ sở dữ liệu, biến môi trường hoặc thư viện của hãng.
- Khi dùng `mcp`, những gì ứng dụng đọc sẽ tới công ty đứng sau nó: nội dung thông báo, và với `scan` là tên dự án, tên tệp, số dòng, đường dẫn API.
- NoosBridge chỉ kiểm soát công cụ của chính nó. Ứng dụng AI nào tự đọc và sửa được tệp thì cũng có thể mở danh sách khách hoặc tự xoá dòng `draft`. NoosBridge có dặn nó đừng làm, nhưng không chặn được.
- Danh sách khách lưu thành tệp chữ được nhận ra nhờ tiêu đề cột. Không có dòng tiêu đề thì nó giống mọi tệp chữ khác, nên đừng để tệp như vậy trong thư mục đó.
- Câu trích chứng minh chữ đó có trong nguồn, không chứng minh bản nháp hiểu đúng. Hãy xem kỹ nhất phần điều kiện: thừa một điều kiện là có thể giấu mất một khách bị ảnh hưởng.
- `mcp` mới thử với Claude Code.
- Giao diện web mới thử trên Chromium.

## Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [Danh bạ nhà cung cấp](docs/VENDORS.md) | Thêm hoặc sửa một nhà cung cấp |
| [Thông báo mẫu](examples/thong-bao.yaml) | Từng phần của một thông báo, có chú thích |
| [Nhật ký thay đổi](CHANGELOG.md) | Mỗi phiên bản có gì mới (tiếng Anh) |

## Đóng góp

Dễ nhất là thêm hoặc sửa một nhà cung cấp. Đọc [CONTRIBUTING.md](CONTRIBUTING.md), rồi [hướng dẫn chung của Noosforge](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.vi.md).

## Bảo mật

Vui lòng không mở issue công khai cho lỗi bảo mật. Đọc [chính sách bảo mật](https://github.com/Noosforge-Laboratory/.github/blob/main/SECURITY.md).

## Giấy phép

[Apache-2.0](LICENSE). Tên các nhà cung cấp thuộc về chủ sở hữu của họ. NoosBridge không có liên kết với họ.

---

<p align="center"><sub>Thực hiện bởi <b><a href="https://github.com/Noosforge-Laboratory">Noosforge</a></b> · <a href="#top">Về đầu trang ↑</a></sub></p>
