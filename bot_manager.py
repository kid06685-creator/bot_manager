import json
import os
import requests

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

# ملف تخزين القنوات الخاصة بك
CHANNELS_FILE = "channels.json"
# ملف الطابور القادم من قارئ الصور
QUEUE_FILE = "photo_queue.json"


def load_data(filepath):
    if not os.path.exists(filepath):
        return {}
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(filepath, data):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def tg_call(method, payload):
    try:
        r = requests.post(f"{API_URL}/{method}", json=payload, timeout=20)
        return r.json()
    except Exception as e:
        print(f"Error calling {method}: {e}")
        return {"ok": False}


def send_message(chat_id, text):
    return tg_call("sendMessage", {"chat_id": chat_id, "text": text})


def build_keyboard(token):
    channels = load_data(CHANNELS_FILE)
    items = list(channels.items())
    rows = []

    for i in range(0, len(items), 2):
        row = []
        for key, info in items[i : i + 2]:
            row.append({
                "text": f"نشر: {info['title']}",
                "callback_data": f"pub|{key}|{token}",
            })
        rows.append(row)

    rows.append([{"text": "تخطي ⏭️", "callback_data": f"skip|0|{token}"}])
    return {"inline_keyboard": rows}


def delete_local_file(path):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except Exception as e:
            print(f"Error delete file: {e}")


def handle_message(msg):
    chat_id = msg.get("chat", {}).get("id")
    from_id = msg.get("from", {}).get("id")
    text = (msg.get("text") or "").strip()

    if not chat_id:
        return

    if from_id != ADMIN_ID:
        send_message(chat_id, "غير مصرح لك باستخدام هذا البوت.")
        return

    if text == "/start":
        queue = load_data(QUEUE_FILE)
        channels = load_data(CHANNELS_FILE)
        send_message(
            chat_id,
            "البوت شغال وجاهز ✅\n"
            f"عدد القنوات المحفوظة: {len(channels)}\n"
            f"المنشورات في الطابور: {len(queue)}",
        )
    elif text == "/status":
        send_message(chat_id, "الحالة: متصل ويعمل (Live) ✅")
    else:
        send_message(chat_id, "تم استلام رسالتك. استخدم /start لفحص الحالة.")


def main():
    offset = None
    print("جاري تشغيل بوت التحكم...")

    while True:
        updates = tg_call("getUpdates", {"offset": offset, "timeout": 30})
        if not updates.get("ok"):
            continue

        for upd in updates.get("result", []):
            offset = upd["update_id"] + 1

            # معالجة الرسائل النصية مثل /start
            msg = upd.get("message")
            if msg:
                handle_message(msg)
                continue

            # معالجة الأزرار الشفافة
            cq = upd.get("callback_query")
            if cq:
                from_id = cq["from"]["id"]
                cq_id = cq["id"]
                cq_msg = cq.get("message", {})
                chat_id = cq_msg.get("chat", {}).get("id")
                msg_id = cq_msg.get("message_id")

                if from_id != ADMIN_ID:
                    tg_call(
                        "answerCallbackQuery",
                        {
                            "callback_query_id": cq_id,
                            "text": "غير مصرح لك",
                            "show_alert": True,
                        },
                    )
                    continue

                data = cq.get("data", "")
                parts = data.split("|", 2)
                if len(parts) != 3:
                    continue

                action, target_key, token = parts
                queue = load_data(QUEUE_FILE)
                post_data = queue.get(token)

                if action == "skip":
                    if chat_id and msg_id:
                        tg_call(
                            "editMessageCaption",
                            {
                                "chat_id": chat_id,
                                "message_id": msg_id,
                                "caption": (
                                    cq_msg.get("caption", "") + "\n\n— تم التخطي ⏭️"
                                )[:1024],
                            },
                        )
                    if post_data:
                        delete_local_file(post_data.get("img_path"))
                        queue.pop(token, None)
                        save_data(QUEUE_FILE, queue)
                    tg_call("answerCallbackQuery", {"callback_query_id": cq_id, "text": "تم التخطي"})

                elif action == "pub":
                    channels = load_data(CHANNELS_FILE)
                    target = channels.get(target_key)

                    if not target or not post_data:
                        tg_call(
                            "answerCallbackQuery",
                            {
                                "callback_query_id": cq_id,
                                "text": "القناة غير موجودة أو انتهت صلاحية المنشور",
                                "show_alert": True,
                            },
                        )
                        continue

                    img_path = post_data.get("img_path")
                    if img_path and os.path.exists(img_path):
                        with open(img_path, "rb") as photo_file:
                            res = requests.post(
                                f"{API_URL}/sendPhoto",
                                data={
                                    "chat_id": target["chat_id"],
                                    "caption": post_data.get("caption", "@Channel_Username"),
                                },
                                files={"photo": photo_file},
                                timeout=30,
                            ).json()

                        if res.get("ok"):
                            tg_call(
                                "editMessageCaption",
                                {
                                    "chat_id": chat_id,
                                    "message_id": msg_id,
                                    "caption": (
                                        cq_msg.get("caption", "")
                                        + f"\n\n— نُشر في: {target['title']} ✅"
                                    )[:1024],
                                },
                            )
                            delete_local_file(img_path)
                            queue.pop(token, None)
                            save_data(QUEUE_FILE, queue)
                            tg_call("answerCallbackQuery", {"callback_query_id": cq_id, "text": "تم النشر"})
                        else:
                            tg_call(
                                "answerCallbackQuery",
                                {
                                    "callback_query_id": cq_id,
                                    "text": f"خطأ بالنشر: {res.get('description')}",
                                    "show_alert": True,
                                },
                            )


if __name__ == "__main__":
    main()
