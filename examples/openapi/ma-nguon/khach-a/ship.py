"""Mã mẫu: khách A gọi thẳng API của hãng."""
import requests


def cancel(order_id, token):
    return requests.post(f"https://api.giaovanmau.example/v1/orders/{order_id}/cancel", headers={"Token": token})
