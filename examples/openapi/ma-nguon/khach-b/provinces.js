// Mã mẫu: khách B chỉ lấy danh sách tỉnh, API này không đổi.
export const provinces = () => fetch("https://api.giaovanmau.example/v1/provinces").then((r) => r.json());
