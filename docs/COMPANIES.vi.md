# Dựng công ty AI cho dự án của bạn

Một công ty chỉ là vài tệp trong kho mã của bạn. Một lệnh kiểm nói điều gì đang sai. Một vai AI sửa, vai thứ hai soi lại, rồi quy tắc cố định quyết định thứ gì bạn cần xem. Nó chạy trên GitHub Actions bằng gói Claude của chính bạn.

Phần này mới có ở bản 0.4. Các bước không dùng AI được chạy trên GitHub trong mọi lượt kiểm thử của dự án này. Các vai AI mới được thử bằng vai đóng thế, chưa chạy liên tục nhiều ngày, nên hãy bắt đầu với một dự án mà sai sót không gây hại lớn.

## Dựng một công ty

Bạn cần một kho Git, Python 3.11 trở lên và [công cụ dòng lệnh của GitHub](https://cli.github.com). Muốn chạy thử một ngày trên máy thì cần thêm [Claude Code](https://code.claude.com/docs/en/setup).

```
uv tool install git+https://github.com/Noosforge-Laboratory/noosbridge
cd your-project
noosbridge company new docs
noosbridge company try docs --look
noosbridge company try docs
noosbridge company check
```

- `new` tạo các tệp. Không có gì được gửi đi.
- `try --look` chỉ chạy lệnh kiểm. `try` diễn trọn một ngày trong một bản sao: cho xem thay đổi, vai soát nói gì, và bạn có phải duyệt không. Lệnh này dùng gói Claude của bạn và không đăng gì. Các vai chỉ thấy những tệp đã đưa vào Git, và tệp mới ở nơi chúng được phép làm việc.
- `check` xem kho của bạn trên GitHub và liệt kê những gì còn thiếu, kèm lệnh để làm từng việc. Nó không thay đổi gì.

## Các mẫu

| Mẫu | Làm gì | Bằng chứng cho một thay đổi |
|---|---|---|
| `docs` | Giữ tài liệu đúng: liên kết hỏng hoặc đã dời, tệp và tuỳ chọn không còn, bản dịch thiếu phần | Lệnh kiểm thấy ít vấn đề hơn và không có vấn đề mới |
| `record` | Giữ các dữ kiện lấy từ trang công khai, mục nào cũng có câu trích | Câu trích nào cũng tìm lại được trên trang |
| `tasks` | Làm việc bạn viết trong issue có nhãn `company: tasks` | Không máy nào chứng minh được, nên bạn duyệt mọi thay đổi |
| `answers` | Soạn câu trả lời khi bạn viết "Soạn câu trả lời cho issue 12" trong issue có nhãn `company: answers` | Không máy nào chứng minh được, nên câu nào cũng chỉ được gửi sau khi bạn duyệt |
| `model` | Huấn luyện một mô hình nhỏ từ văn bản của bạn, mỗi tuần tìm cách học tốt hơn một lần, và đăng bản tốt hơn lên Hugging Face | Đo trên những văn bản mà mô hình chưa từng thấy |

Một công ty có thể có nhiều dòng việc: chạy lại `new` với mẫu khác. Muốn dùng lệnh kiểm riêng, đổi `check` trong `company/company.yaml` thành lệnh bất kỳ, miễn là nó kết thúc bằng 0 khi không có gì sai, và bằng 1 sau khi in mỗi vấn đề một dòng. Đổi tệp đó xong thì chạy `noosbridge company sync`.

Nếu lệnh kiểm cần chương trình riêng, hãy cài chúng trong `.github/actions/company-setup/action.yml` rồi chạy `sync`. Bước này chỉ chạy trong những việc không giữ bí mật nào.

## Một ngày

| Bước | Diễn ra điều gì | Được phép làm gì |
|---|---|---|
| look | Chạy lệnh kiểm và chọn tối đa mười vấn đề | Đọc |
| write | Một vai AI sửa tệp. Không cửa sổ lệnh, không vào web | Đọc, giữ token gói Claude của bạn |
| prove | Chạy lại lệnh kiểm với thay đổi | Đọc |
| review | Vai AI thứ hai tìm lỗi, không được biết lý do của vai đầu | Đọc, giữ token gói Claude của bạn |
| publish | Quy tắc cố định mở pull request, và ghép luôn nếu bạn cho phép. Không AI, không chạy mã của dự án | Ghi |

Mỗi vấn đề được thử một lần. Việc không giải được nằm trong danh sách ở một issue, và được để yên cho tới khi bạn đóng issue đó. Thay đổi bạn đã đóng sẽ không được đề nghị lại. Khi còn một thay đổi chờ bạn, dòng việc đó không bắt đầu việc khác.

## Việc gì phải chờ bạn

Mọi việc, cho tới khi bạn ghi `alone: true` cho một dòng việc. Khi đó chữ và dữ liệu tự được đăng nếu lệnh kiểm, vai soát và quy tắc đều đồng ý. Những thứ sau vẫn chờ bạn: mã và thiết lập, địa chỉ web mới, dòng mới trong khối mã, tệp bị xoá, thay đổi lớn hoặc bỏ đi nhiều. Thay đổi đụng tới chính công ty, quy trình GitHub, tệp lệnh hoặc tệp ẩn thì bị từ chối.

Một việc chỉ được làm khi người viết là chủ kho, thành viên của tổ chức hoặc cộng tác viên. Gắn nhãn cho issue của người lạ thì không có tác dụng.

Với `tests: tests.yml`, dòng việc còn chạy quy trình kiểm thử của bạn trên thay đổi, trước khi bạn xem. Hãy chọn quy trình không dùng bí mật nào.

## Công cụ của dịch vụ khác

Một dòng việc có thể dùng công cụ của dịch vụ khác qua [MCP](https://modelcontextprotocol.io). Bạn ghi tên từng công cụ trong `company/company.yaml`:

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

- Công cụ ghi ở `read` trả lời ngay. Dịch vụ phải khai rằng công cụ đó chỉ đọc, nếu không thì vai AI không bắt đầu.
- Công cụ ghi ở `propose` lúc đầu chưa làm gì cả. Lệnh gọi được ghi vào pull request để bạn đọc từng chữ. Bạn ghép xong thì một bước không có AI mới gọi, đúng một lần. Nếu hỏng, nó không tự thử lại.
- Vai AI không bao giờ cầm token. Một chương trình của NoosBridge đứng giữa vai và dịch vụ, chỉ chuyển những công cụ bạn đã ghi tên, và ghi lại mọi câu đã hỏi.
- `token` là tên của một bí mật trên GitHub, không phải chính token. `GITHUB_TOKEN` có sẵn trong mọi quy trình, và sau khi ghép nó chỉ ghi được vào issue. Với dịch vụ khác, hãy lưu một token chỉ đọc trong môi trường `company`, và một token được ghi trong `company-tools`. Lệnh `noosbridge company check` in sẵn các lệnh cần chạy.
- Câu hỏi nào cũng rời khỏi dự án của bạn. Với kho riêng tư, chỉ nối những dịch vụ mà bạn sẵn lòng cho xem dự án.

Muốn thử dòng việc như vậy trên máy, hãy cài NoosBridge kèm phần MCP. Lệnh `try` có hỏi các dịch vụ, nhưng không thực hiện lệnh gọi nào được đề xuất:

    uv tool install "noosbridge[mcp] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    GITHUB_TOKEN=$(gh auth token) noosbridge company try answers --task "Soạn câu trả lời cho issue 12"

## Mô hình nhỏ của riêng bạn

Mẫu `model` dành cho một câu hỏi có hoặc không mà bạn phải hỏi trên rất nhiều đoạn văn ngắn: tin nhắn này có phải lời phàn nàn không, thông báo này có nói là sắp ngừng thứ gì không? Mô hình nhỏ, học trên máy của GitHub không cần card đồ họa, và trả lời được trên mọi laptop.

    noosbridge company new model

Lệnh này viết một thư mục `model/`:

| Tệp | Nội dung | Ai sửa |
|---|---|---|
| `examples.csv` | Văn bản của bạn, mỗi dòng kèm 1 là có, 0 là không | Con người |
| `data.py` | Văn bản nào để học, văn bản nào giữ lại để đo | Con người |
| `model.yaml` | Cách lọc đơn giản bạn đang dùng, các mục tiêu, và tên trên Hugging Face | Con người |
| `recipe.yaml` | Mô hình học như thế nào | Bạn, hoặc một vai AI qua pull request |

- Mô hình phải thắng cách lọc bạn đang có. Cách lọc đó tìm ra các ứng viên, mô hình xếp cái chắc nhất lên trước. Điểm số là trong phần bạn phải đọc có bao nhiêu phần đúng, khi bạn bỏ sót nhiều nhất 5% những gì cách lọc đã tìm ra.
- Bản mới chỉ được đăng khi thắng cả cách lọc lẫn bản đang có. Hai bản cùng đọc một bộ văn bản. Bước huấn luyện không biết token nào, còn bước cầm token thì không chạy mã của dự án.
- Nhãn phải do người hoặc do luật cố định đặt ra. [Điều khoản của Anthropic](https://www.anthropic.com/legal/aup) cấm huấn luyện mô hình bằng những gì Claude viết hay quyết định nếu chưa được Anthropic đồng ý, và các dịch vụ AI khác cũng có luật tương tự. Vì vậy các vai AI chỉ thấy con số, không bao giờ viết hay gắn nhãn văn bản.
- Một vai AI thử nhiều cách học thì sớm muộn cũng có cách khớp bộ đo nhờ may mắn. Thỉnh thoảng hãy thêm văn bản mới vào bộ đo.

Muốn huấn luyện trên máy mình, cần cài thêm khoảng 1 GB chương trình:

    uv tool install "noosbridge[model] @ git+https://github.com/Noosforge-Laboratory/noosbridge"
    noosbridge company model check model

Muốn đăng, hãy ghi `hub: ten-ban/ten-mo-hinh` trong `model.yaml`. Khi đó `noosbridge company check` in ra cách lưu một token chỉ được ghi vào đúng mô hình này.

## Theo dõi và tắt

    noosbridge serve
    noosbridge company status
    gh variable set COMPANY --body off

Lệnh đầu mở NoosBridge trong trình duyệt. Mục Các công ty AI liệt kê mọi công ty bạn đã dùng trên máy này: việc chờ duyệt kèm thay đổi, kiểm thử và lý do, các lượt chạy gần nhất, và các vai đã dùng bao nhiêu gói Claude của bạn. Bạn duyệt, từ chối, bật và tắt ngay ở đó. Trang chỉ mở được trên máy này và dùng tài khoản `gh` của bạn. Thứ được duyệt đúng là thứ bạn đã xem: nếu thay đổi bị thay giữa chừng, trang sẽ yêu cầu bạn đọc lại.

Lệnh thứ hai cho xem các lượt chạy gần nhất, việc chờ bạn và việc không giải được. Lệnh thứ ba dừng mọi dòng việc. Muốn chạy thử có hạn, đặt biến `COMPANY_UNTIL` là ngày cuối, ví dụ `2027-01-31`. Công ty cũng tự nghỉ khi gói của bạn đã dùng 75% hạn mức tuần; đổi mức này ở `limits` trong `company/company.yaml`.

## Từ ứng dụng AI khác

[Máy chủ MCP](NOTICES.vi.md) có hai công cụ cho việc này. `company_status` cho biết tình hình công ty. `draft_company_task` soạn một việc thành tệp trên máy bạn. Bạn đọc rồi tự giao cho công ty:

    noosbridge company task company-work/tasks/NAME.md

Không công cụ nào duyệt thay đổi hay bật tắt công ty thay bạn.

## Giới hạn

- Hiện các vai chỉ dùng Claude, và công ty chỉ chạy trên GitHub.
- Kho riêng tư tốn số phút trong gói GitHub của bạn. Kho công khai chạy miễn phí.
- Lệnh kiểm chỉ chứng minh những gì nó nhìn vào. `docs` không biết một câu có đúng sự thật không.
- `docs` và `record` không đọc được trang cần đăng nhập hoặc cần JavaScript.
- Chữ trên trang web, trong issue và do công cụ trả về có thể tìm cách lái một vai AI. Vai AI không tự gửi được gì, và quy tắc không nghe theo những chữ đó, nhưng bạn vẫn nên đọc thay đổi và các lệnh gọi trước khi duyệt.
