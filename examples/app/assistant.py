import os

from openai import OpenAI

client = OpenAI()
MODEL = os.getenv("CHAT_MODEL", "gpt-3.5-turbo")


def answer(question: str) -> str:
    reply = client.responses.create(model=MODEL, input=question)
    return reply.output_text


def read_aloud(text: str) -> bytes:
    return client.audio.speech.create(model="tts-1", voice="alloy", input=text).content
