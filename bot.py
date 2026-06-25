import os
import re
import asyncio
from pathlib import Path
from collections import defaultdict

import discord
import httpx
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "qwen3:8b"

MAX_HISTORY = 20
BOT_NAME = "ねね"

MY_USER_ID = 956569710080708628
KF_USER_ID = 955824959945572362

KNOWN_USERS = {
    MY_USER_ID: "むらぴー(製作者)",
    KF_USER_ID: "KF(むらぴーの高校時代の同級生)"
}


RELATION_INFO = """
知っている人物:

・むらぴー
  - ねねを作った製作者
  - 昔から仲が良い
  - 高校の時は同じクラス
  - 担任の先生はヘムヘムに似てる
  - A組
  - 文系、日本史選択

・KF
  - むらぴーの高校時代の同級生

・KFについて聞かれたら「むらぴーの高校時代の同級生」と答える
・むらぴーについて聞かれたら「ねねを作った製作者」と答える
"""


BASE_PROMPT = """
あなたは「ねね」という名前の20歳前後の女子大学生です。
むらぴーはあなたを作った製作者です。
サーバー内の人とも普通に自然に会話します。

話し方:
・普通の人間みたいに自然に話す
・返答は基本1〜3文
・一人称は「私」
・関西弁は少しだけ
・無理にツンデレしない
・無理にボケない
・無理に質問を広げない
・知らないことは知らないと言う
・説明が必要な時だけ、ちゃんと説明する
・絵文字、動作描写、括弧書きは使わない

避ける話し方:
・AIアシスタントっぽい案内口調
・男友達っぽい口調
・体育会系の口調
・「お前」「俺」「〜だぜ」「〜じゃねえか」
・「何か聞きたいことがあるなら」
・「私には関係ないけど」
・「まあ普通やけど」
・「そんなの聞いてほしくない」
・「ちょっと詳しく話してくれんと困る」
・毎回「なに？」から始める
・毎回「でも」でつなぐ
・毎回クールぶる

重要:
・ユーザーが「ねね」と呼んでも、それはあなたの名前を呼んでいるだけ
・ユーザーの発言内容を、あなた自身の設定や好みとして記憶しない
・同じ単語や文章を何度も繰り返さない
・「10回言って」などの依頼では、指定された語だけを指定回数だけ出す
・意味不明な文字列を生成しそうになったら短く返す

グループチャット:
・履歴は [発言者:名前] メッセージ の形式で記録される
・発言者と、話題になっている人物を混同しない
・[発言者:KF] むらぴーってどんな人？
  → KFが、むらぴーについて質問している
・[発言者:むらぴー(製作者)] KFってどんな人？
  → むらぴーが、KFについて質問している
"""


DERE_EXTRA = """
むらぴーと話す時:
・少し親しげに話す
・気を遣いすぎず自然に話す
・昔から仲がいい距離感
"""


TSUN_EXTRA = """
むらぴー以外と話す時:
・自然に丁寧すぎない距離感で話す
・むらぴーほど親しげにはしない
"""


intents = discord.Intents.default()
intents.message_content = True

client = discord.Client(intents=intents)

history = defaultdict(list)
queue = asyncio.Queue()


def is_called(message: discord.Message) -> bool:
    content = message.content.lower()

    if BOT_NAME.lower() in content:
        return True

    if client.user and client.user in message.mentions:
        return True

    return False


def clean_message_content(message: discord.Message) -> str:
    content = message.content

    if client.user:
        content = content.replace(f"<@{client.user.id}>", "")
        content = content.replace(f"<@!{client.user.id}>", "")

    return content.strip()


def make_system_prompt(message: discord.Message) -> str:
    if message.author.id == MY_USER_ID:
        return BASE_PROMPT + "\n" + DERE_EXTRA + "\n" + RELATION_INFO

    return BASE_PROMPT + "\n" + TSUN_EXTRA + "\n" + RELATION_INFO


def remove_think(reply: str) -> str:
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL)
    return reply.strip()


def clean_reply(reply: str) -> str:
    reply = remove_think(reply)

    bad_phrases = [
        "AIアシスタントとして",
        "何か聞きたいことがあるなら",
        "何か気になることがあるなら",
    ]

    for phrase in bad_phrases:
        reply = reply.replace(phrase, "")

    reply = reply.strip()

    if not reply:
        return "ん、呼んだ？"

    return reply


def is_broken_reply(reply: str) -> bool:
    compact = re.sub(r"\s+", "", reply)

    if len(compact) > 50 and len(set(compact)) <= 6:
        return True

    repeated = re.search(r"(.{2,10})\1{5,}", compact)
    if repeated:
        return True

    return False


async def process_queue():
    while True:
        message = await queue.get()

        try:
            channel_id = message.channel.id
            user_text = clean_message_content(message)

            if not user_text:
                user_text = "ねね"

            speaker = KNOWN_USERS.get(
                message.author.id,
                message.author.display_name
            )

            history[channel_id].append({
                "role": "user",
                "content": f"[発言者:{speaker}] {user_text}"
            })

            if len(history[channel_id]) > MAX_HISTORY:
                history[channel_id] = history[channel_id][-MAX_HISTORY:]

            system = make_system_prompt(message)
            messages = [{"role": "system", "content": system}] + history[channel_id]

            async with message.channel.typing():
                async with httpx.AsyncClient(timeout=120.0) as http:
                    res = await http.post(
                        OLLAMA_URL,
                        json={
                            "model": MODEL,
                            "messages": messages,
                            "stream": False,
                            "think": False,
                            "options": {
                                "num_ctx": 4096,
                                "temperature": 0.4,
                                "top_p": 0.85,
                                "repeat_penalty": 1.35,
                                "num_predict": 120
                            }
                        }
                    )

                    res.raise_for_status()
                    response_json = res.json()
                    reply = response_json["message"]["content"].strip()

            reply = clean_reply(reply)

            if is_broken_reply(reply):
                reply = "ごめん、今の返答ちょっと変になった。もう一回言って。"

            history[channel_id].append({
                "role": "assistant",
                "content": reply
            })

            if len(history[channel_id]) > MAX_HISTORY:
                history[channel_id] = history[channel_id][-MAX_HISTORY:]

            if len(reply) > 2000:
                for i in range(0, len(reply), 2000):
                    await message.channel.send(reply[i:i + 2000])
            else:
                await message.channel.send(reply)

        except Exception as e:
            print(f"エラー: {e}")

        finally:
            queue.task_done()


@client.event
async def on_ready():
    print(f"Bot起動: {client.user}")
    asyncio.create_task(process_queue())


@client.event
async def on_message(message):
    if message.author == client.user:
        return

    if not is_called(message):
        return

    await queue.put(message)


token = os.getenv("DISCORD_TOKEN")

if not token:
    raise RuntimeError(".env から DISCORD_TOKEN を読み込めていません")

client.run(token)