# Danh bạ nhà cung cấp

Danh bạ nằm trong `noosbridge/data/vendors/`. Mỗi tệp YAML là một nhà cung cấp: nền tảng bán hàng, hãng vận chuyển, cổng thanh toán hoặc nhà cung cấp hoá đơn điện tử.

`noosbridge check` dùng danh bạ để biết "GHN" và "Giao Hàng Nhanh" là một. Tên không có trong danh bạ được xếp vào nhóm "thiếu dữ liệu". Vì vậy, thiếu một tên không gây kết luận sai. Ghi sai một tên thì có.

## Thêm một nhà cung cấp

1. Tạo tệp `ten-nha-cung-cap.yaml`. Tên tệp chỉ gồm chữ thường không dấu, số và dấu gạch ngang.
2. Điền `name` và `kinds`. Hai mục này là bắt buộc.
3. Mở từng trang bạn định ghi. Chỉ ghi những gì bạn đọc được trên trang đó.
4. Ghi ngày mở trang vào `checked`.
5. Chạy `uv run pytest -q tests/test_vendors.py`.
6. Gửi pull request, kèm đường dẫn tới trang bạn đã đọc.

Ví dụ:

```yaml
name: SuperShip
kinds: [carrier]
aliases: [supership.vn, mysupership]
homepage: https://supership.vn
docs: https://docs.developers.supership.vn/guide/
api_hosts: [api.mysupership.vn]
watch:
  - {type: changelog, url: "https://docs.developers.supership.vn/guide/changelog.html"}
checked: 2026-12-30
```

## Các mục

| Mục | Nội dung |
| --- | --- |
| `name` | Tên chính thức, hiện trong báo cáo. |
| `kinds` | Một hoặc nhiều loại: `platform` (nền tảng), `carrier` (vận chuyển), `payment` (thanh toán), `invoice` (hoá đơn). |
| `aliases` | Các cách gọi khác. |
| `homepage` | Trang chủ. |
| `docs` | Tài liệu dành cho lập trình viên. |
| `api_hosts` | Tên miền của API chính thức, ví dụ `api.example.vn`. Không ghi `https://` hay đường dẫn. Không ghi máy chủ thử nghiệm. |
| `watch` | Các trang `noosbridge watch` sẽ theo dõi. `type` là `changelog`, `docs`, `news`, `status` hoặc `openapi`. |
| `checked` | Ngày gần nhất có người mở lại mọi đường dẫn trong tệp. |
| `note` | Một, hai câu ngắn, chỉ khi cần. |

Mọi đường dẫn phải bắt đầu bằng `https://`. Không chắc mục nào thì bỏ mục đó. Tệp chỉ có tên và loại vẫn dùng được.

## Tên gọi khác

Đây là phần dễ gây hại nhất. Một tên gắn nhầm hãng có thể khiến khách đang bị ảnh hưởng được báo là không.

- Chỉ ghi tên khi nó chỉ một nhà cung cấp trong cùng loại. Ở cột hãng vận chuyển, "nhanh" có thể là Nhanh.vn hoặc Giao Hàng Nhanh, nên không ghi.
- Không ghi cách gọi chung như "e-invoice" hay "hóa đơn điện tử".
- Không ghi các bản chỉ khác chữ hoa, dấu, khoảng trắng hoặc dấu câu. Công cụ đã tự bỏ qua những khác biệt này.
- Nên ghi tên cũ, vì dữ liệu cũ vẫn dùng. Thêm một dòng `#` dẫn tới trang cho biết việc đổi tên.

Tên chỉ dùng trong công ty bạn thì ghi vào mục `names` của tệp thông báo, không ghi vào danh bạ.

## Cổng gom nhiều hãng vận chuyển

Không thêm các cổng như Goship hay SuperAI vào loại `carrier`. Đơn của khách có thể đi qua bất kỳ hãng nào phía sau. Nếu có trong danh bạ, khách đó sẽ bị báo nhầm là không ảnh hưởng khi một hãng phía sau ngừng API.

## Nhà cung cấp đã ngừng hoạt động

Giữ lại tệp, vì dữ liệu cũ vẫn còn tên đó. Ghi ngày ngừng và đường dẫn nguồn vào `note`. Xem `ninja-van.yaml`.

## Chọn trang để theo dõi

- Ưu tiên trang ghi thay đổi API. Không có thì dùng trang tài liệu hoặc tin tức.
- Trang phải đọc được khi không đăng nhập và không cần JavaScript. Thêm trang vào tệp rồi thử bằng `uv run noosbridge watch --vendor ten-nha-cung-cap`.
- Nếu trang không cho công cụ tự động đọc, đừng tìm cách vượt qua. Ghi điều đó vào `note`.
- Không thêm trang trạng thái có lịch theo ngày. Trang đó đổi mỗi ngày nên sẽ báo liên tục.

## Sửa thông tin sai

Sửa tệp, cập nhật `checked` rồi gửi pull request kèm nguồn. Nếu không tự sửa được, hãy mở issue và ghi: tên nhà cung cấp, chỗ sai, đường dẫn tới trang có thông tin đúng.
