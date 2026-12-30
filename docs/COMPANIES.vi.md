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

## Theo dõi và tắt

    noosbridge company status
    gh variable set COMPANY --body off

Lệnh đầu cho xem các lượt chạy gần nhất, việc chờ bạn và việc không giải được. Lệnh sau dừng mọi dòng việc. Muốn chạy thử có hạn, đặt biến `COMPANY_UNTIL` là ngày cuối, ví dụ `2027-01-31`. Công ty cũng tự nghỉ khi gói của bạn đã dùng 75% hạn mức tuần; đổi mức này ở `limits` trong `company/company.yaml`.

## Từ ứng dụng AI khác

[Máy chủ MCP](NOTICES.vi.md) có hai công cụ cho việc này. `company_status` cho biết tình hình công ty. `draft_company_task` soạn một việc thành tệp trên máy bạn. Bạn đọc rồi tự giao cho công ty:

    noosbridge company task company-work/tasks/NAME.md

Không công cụ nào duyệt thay đổi hay bật tắt công ty thay bạn.

## Giới hạn

- Hiện các vai chỉ dùng Claude, và công ty chỉ chạy trên GitHub.
- Kho riêng tư tốn số phút trong gói GitHub của bạn. Kho công khai chạy miễn phí.
- Lệnh kiểm chỉ chứng minh những gì nó nhìn vào. `docs` không biết một câu có đúng sự thật không.
- `docs` và `record` không đọc được trang cần đăng nhập hoặc cần JavaScript.
- Chữ trên trang web và trong issue có thể tìm cách lái một vai AI. Các vai không gửi được gì ra ngoài và quy tắc không nghe theo chúng, nhưng bạn vẫn nên đọc thay đổi trước khi duyệt.
