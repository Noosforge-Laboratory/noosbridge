__version__ = "0.8.0"


class InputError(Exception):
    """Dữ liệu đầu vào sai; thông điệp được in thẳng cho người dùng.

    public: thông điệp không trích nội dung tệp khách, dùng khi câu trả lời được gửi cho trợ lý AI.
    """

    def __init__(self, message: str, public: str | None = None):
        super().__init__(message)
        self.public = public
