import asyncio
import json
import os
import threading
import time
import uuid
import requests
from telethon import TelegramClient, events
from telethon.sessions import StringSession

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
ADMIN_ID = int(os.environ["ADMIN_ID"].strip())
API_ID = int(os.environ["API_ID"].strip())
API_HASH = os.environ["API_HASH"].strip()
STRING_SESSION = os.environ.get("STRING_SESSION", "").strip()

API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

CHANNELS_FILE = "channels.json"
QUEUE_FILE = "photo_queue.json"
STATE_FILE = "user_state.json"

queue_lock = threading.Lock()


def load_data(filepath, default=None):
    if default is None:
        default = {}
    if not os.path.exists(filepath):
        return json.loads(json.dumps(default))
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, type(default)) else json.loads(json.dumps(default))
    except Exception as e:
        print(f"Error loading {filepath}: {e}")
        return json.loads(json.dumps(default))


def save_data(filepath, data):
    with queue_lock:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def tg_call(method, payload):
    try:
        r = requests.post(f"{API_URL}/{method}", json=payload, timeout=25)
        return r.json()
    except Exception as e:
        print(f"Error calling {method}: {e}")
        return {"ok": False, "description": str(e)}


def tg_send_photo_file(chat_id, photo_path, caption="", reply_markup=None):
    try:
        data = {"chat_id": str(chat_id), "caption": (caption or "")[:1024]}
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        with open(photo_path, "rb") as f:
            r = requests.post(
                f"{API_URL}/sendPhoto",
                data=data,
                files={"photo": f},
                timeout=40,
            )
        return r.json()
    except Exception as e:
        print(f"Error sending photo file: {e}")
        return {"ok": False, "description": str(e)}


def send_msg(chat_id, text, reply_markup=None, parse_mode=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return tg_call("sendMessage", payload)


def edit_msg(chat_id, message_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return tg_call("editMessageText", payload)


def answer_cq(cq_id, text="", show_alert=False):
    return tg_call(
        "answerCallbackQuery",
        {"callback_query_id": cq_id, "text": text, "show_alert": show_alert},
    )


def get_state(user_id):
    states = load_data(STATE_FILE, {})
    return states.get(str(user_id), {})


def set_state(user_id, state_obj):
    states = load_data(STATE_FILE, {})
    states[str(user_id)] = state_obj
    save_data(STATE_FILE, states)


def clear_state(user_id):
    states = load_data(STATE_FILE, {})
    states.pop(str(user_id), None)
    save_data(STATE_FILE, states)


def normalize_chat_ref(raw):
    val = (raw or "").strip()
    if val.startswith("https://t.me/"):
        val = "@" + val.split("https://t.me/", 1)[1].split("/", 1)[0].lstrip("@")
    elif val.startswith("http://t.me/"):
        val = "@" + val.split("http://t.me/", 1)[1].split("/", 1)[0].lstrip("@")
    if val.lstrip("-").isdigit():
        return int(val)
    if not val.startswith("@"):
        val = "@" + val
    return val


def main_menu_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "📺 قنواتي (إدارة ونشر)", "callback_data": "menu|channels"}],
            [{"text": "➕ إضافة قناة لي", "callback_data": "add_my_ch"}],
            [
                {"text": "📥 إضافة منشور للطابور", "callback_data": "queue|add"},
                {"text": "🗂️ حالة الطابور", "callback_data": "queue|status"},
            ],
        ]
    }


def channels_list_keyboard():
    channels = load_data(CHANNELS_FILE, {})
    rows = []
    for key, info in channels.items():
        title = info.get("title") or str(info.get("chat_id"))
        src_count = len(info.get("sources", []))
        rows.append([
            {
                "text": f"📺 {title} ({src_count} مصدر)",
                "callback_data": f"ch|open|{key}",
            }
        ])
    rows.append([{"text": "➕ إضافة قناة جديدة", "callback_data": "add_my_ch"}])
    rows.append([{"text": "🏠 القائمة الرئيسية", "callback_data": "menu|home"}])
    return {"inline_keyboard": rows}


def channel_settings_keyboard(key):
    channels = load_data(CHANNELS_FILE, {})
    info = channels.get(key, {})
    auto_sig = "مفعّل ✅" if info.get("signature") else "معطّل ❌"
    return {
        "inline_keyboard": [
            [{"text": "🚀 مراجعة ونشر المنشورات", "callback_data": f"pub|next|{key}"}],
            [{"text": "📡 قنوات المصادر لهذه القناة", "callback_data": f"src|list|{key}"}],
            [{"text": "➕ إضافة قناة مصدر", "callback_data": f"src|add|{key}"}],
            [{"text": f"✍️ توقيع/حقوق القناة ({auto_sig})", "callback_data": f"ch|sig|{key}"}],
            [{"text": "🗑️ حذف هذه القناة", "callback_data": f"ch|del|{key}"}],
            [{"text": "⬅️ رجوع لقنواتي", "callback_data": "menu|channels"}],
        ]
    }


def sources_keyboard(key):
    channels = load_data(CHANNELS_FILE, {})
    info = channels.get(key, {})
    sources = info.get("sources", [])
    rows = []
    for idx, src in enumerate(sources):
        rows.append([
            {"text": f"📡 {src}", "callback_data": "noop"},
            {"text": "❌ حذف", "callback_data": f"src|rm|{key}|{idx}"},
        ])
    rows.append([{"text": "➕ إضافة مصدر جديد", "callback_data": f"src|add|{key}"}])
    rows.append([{"text": "⬅️ إعدادات القناة", "callback_data": f"ch|open|{key}"}])
    return {"inline_keyboard": rows}


def get_next_queue_item(target_key):
    queue = load_data(QUEUE_FILE, {})
    channels = load_data(CHANNELS_FILE, {})
    target_sources = set(channels.get(target_key, {}).get("sources", []))

    for token, item in queue.items():
        if not target_sources or item.get("source") in target_sources:
            return token, item
    for token, item in queue.items():
        return token, item
    return None, None


def send_review_post(chat_id, target_key):
    channels = load_data(CHANNELS_FILE, {})
    target = channels.get(target_key)
    if not target:
        send_msg(chat_id, "القناة غير موجودة.", reply_markup=channels_list_keyboard())
        return

    token, item = get_next_queue_item(target_key)
    if not item:
        send_msg(
            chat_id,
            f"لا توجد منشورات في الطابور حالياً لقناة: {target.get('title')}\n"
            "أضف منشوراً للطابور أو أرسل صورة/نصاً هنا ليتم إضافته.",
            reply_markup=channel_settings_keyboard(target_key),
        )
        return

    caption = item.get("caption") or "(بدون نص)"
    src_label = item.get("source") or "يدوي"
    text = (
        f"🎯 القناة الهدف: {target.get('title')}\n"
        f"📡 المصدر: {src_label}\n"
        f"━━━━━━━━━━━━━━\n"
        f"{caption}"
    )
    kb = {
        "inline_keyboard": [
            [
                {"text": "نشر ✅", "callback_data": f"act|pub|{target_key}|{token}"},
                {"text": "تخطي ⏭️", "callback_data": f"act|skip|{target_key}|{token}"},
            ],
            [{"text": "⬅️ إعدادات القناة", "callback_data": f"ch|open|{target_key}"}],
        ]
    }

    photo_id = item.get("photo_file_id")
    img_path = item.get("img_path")

    if photo_id:
        tg_call(
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": photo_id,
                "caption": text[:1024],
                "reply_markup": kb,
            },
        )
    elif img_path and os.path.exists(img_path):
        tg_send_photo_file(chat_id, img_path, caption=text, reply_markup=kb)
    else:
        send_msg(chat_id, text, reply_markup=kb)


def cleanup_temp_media(item):
    img_path = item.get("img_path")
    if img_path and os.path.exists(img_path):
        try:
            os.remove(img_path)
        except Exception as e:
            print(f"Error removing temp media {img_path}: {e}")


def publish_item(target_key, token):
    channels = load_data(CHANNELS_FILE, {})
    queue = load_data(QUEUE_FILE, {})
    target = channels.get(target_key)
    item = queue.get(token)

    if not target or not item:
        return False, "المنشور أو القناة غير متوفرة"

    caption = item.get("caption") or ""
    sig = (target.get("signature") or "").strip()
    if sig and sig not in caption:
        caption = f"{caption}\n\n{sig}".strip()

    photo_id = item.get("photo_file_id")
    img_path = item.get("img_path")

    if photo_id:
        res = tg_call(
            "sendPhoto",
            {"chat_id": target["chat_id"], "photo": photo_id, "caption": caption[:1024]},
        )
    elif img_path and os.path.exists(img_path):
        res = tg_send_photo_file(target["chat_id"], img_path, caption=caption)
    else:
        res = tg_call("sendMessage", {"chat_id": target["chat_id"], "text": caption or "منشور"})

    if res.get("ok"):
        cleanup_temp_media(item)
        with queue_lock:
            queue = load_data(QUEUE_FILE, {})
            queue.pop(token, None)
            save_data(QUEUE_FILE, queue)
        return True, f"تم النشر في {target.get('title')}"
    return False, res.get("description") or "فشل النشر"


def handle_message(msg):
    chat_id = msg.get("chat", {}).get("id")
    from_id = msg.get("from", {}).get("id")
    if not chat_id or from_id != ADMIN_ID:
        if chat_id:
            send_msg(chat_id, "غير مصرح لك باستخدام هذا البوت.")
        return

    text = (msg.get("text") or "").strip()
    state = get_state(from_id)
    step = state.get("step")

    if text in ("/start", "/menu"):
        clear_state(from_id)
        send_msg(chat_id, "لوحة التحكم الرئيسية 👇", reply_markup=main_menu_keyboard())
        return

    if step == "add_my_channel":
        ref = normalize_chat_ref(text)
        chat_info = tg_call("getChat", {"chat_id": ref})
        title = (
            chat_info.get("result", {}).get("title")
            if chat_info.get("ok")
            else str(ref)
        )
        channels = load_data(CHANNELS_FILE, {})
        key = f"ch_{uuid.uuid4().hex[:8]}"
        channels[key] = {
            "chat_id": ref,
            "title": title,
            "sources": [],
            "signature": "",
        }
        save_data(CHANNELS_FILE, channels)
        clear_state(from_id)
        send_msg(
            chat_id,
            f"تمت إضافة القناة: {title} ✅",
            reply_markup=channel_settings_keyboard(key),
        )
        return

    if step == "add_source_channel":
        target_key = state.get("target_key")
        ref = str(normalize_chat_ref(text))
        channels = load_data(CHANNELS_FILE, {})
        if target_key in channels:
            srcs = channels[target_key].setdefault("sources", [])
            if ref not in srcs:
                srcs.append(ref)
                save_data(CHANNELS_FILE, channels)
        clear_state(from_id)
        send_msg(
            chat_id,
            f"تمت إضافة المصدر {ref} ✅",
            reply_markup=sources_keyboard(target_key),
        )
        return

    if step == "set_signature":
        target_key = state.get("target_key")
        channels = load_data(CHANNELS_FILE, {})
        if target_key in channels:
            channels[target_key]["signature"] = "" if text == "-" else text
            save_data(CHANNELS_FILE, channels)
        clear_state(from_id)
        send_msg(
            chat_id,
            "تم تحديث توقيع القناة ✅",
            reply_markup=channel_settings_keyboard(target_key),
        )
        return

    photos = msg.get("photo")
    caption = msg.get("caption") or text or ""
    fwd_from = msg.get("forward_from_chat")
    source_ref = ""
    if fwd_from:
        uname = fwd_from.get("username")
        source_ref = f"@{uname}" if uname else str(fwd_from.get("id"))

    if photos or text or fwd_from:
        queue = load_data(QUEUE_FILE, {})
        token = uuid.uuid4().hex[:10]
        queue[token] = {
            "photo_file_id": photos[-1]["file_id"] if photos else None,
            "img_path": None,
            "caption": caption,
            "source": source_ref,
            "created_at": int(time.time()),
        }
        save_data(QUEUE_FILE, queue)
        clear_state(from_id)
        send_msg(
            chat_id,
            "تمت إضافة المنشور إلى الطابور ✅\nاختر القناة لنشره أو مراجعته:",
            reply_markup=channels_list_keyboard(),
        )


def handle_callback(cq):
    from_id = cq["from"]["id"]
    cq_id = cq["id"]
    msg = cq.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    msg_id = msg.get("message_id")
    data = cq.get("data", "")

    if from_id != ADMIN_ID:
        answer_cq(cq_id, "غير مصرح لك", show_alert=True)
        return

    if data == "noop":
        answer_cq(cq_id)
        return

    if data == "menu|home":
        clear_state(from_id)
        edit_msg(chat_id, msg_id, "لوحة التحكم الرئيسية 👇", main_menu_keyboard())
        answer_cq(cq_id)
        return

    if data == "menu|channels":
        clear_state(from_id)
        edit_msg(chat_id, msg_id, "قنواتك المحفوظة 👇", channels_list_keyboard())
        answer_cq(cq_id)
        return

    if data == "add_my_ch":
        set_state(from_id, {"step": "add_my_channel"})
        send_msg(
            chat_id,
            "أرسل الآن يوزر قناتك (مثال: @MyChannel) أو رابطها أو المعرف الرقمي (-100...):",
        )
        answer_cq(cq_id)
        return

    if data == "queue|add":
        set_state(from_id, {"step": "add_queue_post"})
        send_msg(chat_id, "أرسل الآن الصورة أو النص أو وجّه منشوراً هنا لإضافته للطابور.")
        answer_cq(cq_id)
        return

    if data == "queue|status":
        queue = load_data(QUEUE_FILE, {})
        channels = load_data(CHANNELS_FILE, {})
        edit_msg(
            chat_id,
            msg_id,
            f"📊 حالة النظام:\n• عدد قنواتك: {len(channels)}\n• المنشورات في الطابور: {len(queue)}",
            main_menu_keyboard(),
        )
        answer_cq(cq_id)
        return

    parts = data.split("|")

    if parts[0] == "ch" and parts[1] == "open":
        key = parts[2]
        channels = load_data(CHANNELS_FILE, {})
        info = channels.get(key)
        if not info:
            answer_cq(cq_id, "القناة غير موجودة", show_alert=True)
            return
        txt = (
            f"⚙️ إعدادات القناة: {info.get('title')}\n"
            f"المعرف: {info.get('chat_id')}\n"
            f"عدد المصادر: {len(info.get('sources', []))}\n"
            f"التوقيع: {info.get('signature') or 'بدون'}"
        )
        edit_msg(chat_id, msg_id, txt, channel_settings_keyboard(key))
        answer_cq(cq_id)
        return

    if parts[0] == "ch" and parts[1] == "sig":
        key = parts[2]
        set_state(from_id, {"step": "set_signature", "target_key": key})
        send_msg(chat_id, "أرسل نص التوقيع/الحقوق لهذه القناة (أو أرسل - لإلغائه):")
        answer_cq(cq_id)
        return

    if parts[0] == "ch" and parts[1] == "del":
        key = parts[2]
        channels = load_data(CHANNELS_FILE, {})
        channels.pop(key, None)
        save_data(CHANNELS_FILE, channels)
        edit_msg(chat_id, msg_id, "تم حذف القناة ✅", channels_list_keyboard())
        answer_cq(cq_id, "تم الحذف")
        return

    if parts[0] == "src" and parts[1] == "list":
        key = parts[2]
        edit_msg(chat_id, msg_id, "📡 قنوات المصادر المرتبطة بالقناة:", sources_keyboard(key))
        answer_cq(cq_id)
        return

    if parts[0] == "src" and parts[1] == "add":
        key = parts[2]
        set_state(from_id, {"step": "add_source_channel", "target_key": key})
        send_msg(chat_id, "أرسل يوزر قناة المصدر (مثال: @SourceChannel) لإضافتها لهذه القناة:")
        answer_cq(cq_id)
        return

    if parts[0] == "src" and parts[1] == "rm":
        key, idx_str = parts[2], parts[3]
        channels = load_data(CHANNELS_FILE, {})
        srcs = channels.get(key, {}).get("sources", [])
        idx = int(idx_str)
        if 0 <= idx < len(srcs):
            srcs.pop(idx)
            save_data(CHANNELS_FILE, channels)
        edit_msg(chat_id, msg_id, "📡 قنوات المصادر المرتبطة بالقناة:", sources_keyboard(key))
        answer_cq(cq_id, "تم حذف المصدر")
        return

    if parts[0] == "pub" and parts[1] == "next":
        key = parts[2]
        answer_cq(cq_id)
        send_review_post(chat_id, key)
        return

    if parts[0] == "act" and len(parts) == 4:
        action, target_key, token = parts[1], parts[2], parts[3]
        queue = load_data(QUEUE_FILE, {})
        item = queue.get(token)
        if action == "skip":
            if item:
                cleanup_temp_media(item)
            with queue_lock:
                queue = load_data(QUEUE_FILE, {})
                queue.pop(token, None)
                save_data(QUEUE_FILE, queue)
            answer_cq(cq_id, "تم التخطي ⏭️")
            send_review_post(chat_id, target_key)
        elif action == "pub":
            ok, info_txt = publish_item(target_key, token)
            answer_cq(cq_id, info_txt, show_alert=not ok)
            send_review_post(chat_id, target_key)
        return

    answer_cq(cq_id)


async def run_userbot():
    if not STRING_SESSION:
        print("STRING_SESSION غير مضبوط؛ تم إيقاف الـ Userbot لتفادي طلب إدخال الهاتف على Render.")
        return

    client = TelegramClient(StringSession(STRING_SESSION), API_ID, API_HASH)

    @client.on(events.NewMessage)
    async def handler(event):
        if not event.is_channel:
            return

        chat = await event.get_chat()
        username = getattr(chat, "username", None)
        chat_ref = f"@{username}" if username else str(chat.id)

        channels = load_data(CHANNELS_FILE, {})
        monitor_sources = set()
        for info in channels.values():
            for src in info.get("sources", []):
                monitor_sources.add(str(src).strip())

        if chat_ref not in monitor_sources and str(chat.id) not in monitor_sources:
            return

        text = event.raw_text or ""
        token = uuid.uuid4().hex[:10]

        photo_path = None
        if event.photo:
            photo_bytes = await event.download_media(file=bytes)
            if photo_bytes:
                os.makedirs("temp_media", exist_ok=True)
                photo_path = os.path.join("temp_media", f"{token}.jpg")
                with open(photo_path, "wb") as f:
                    f.write(photo_bytes)

        queue = load_data(QUEUE_FILE, {})
        queue[token] = {
            "photo_file_id": None,
            "img_path": photo_path,
            "caption": text,
            "source": chat_ref,
            "created_at": int(time.time()),
        }
        save_data(QUEUE_FILE, queue)

    print("جاري تشغيل الـ Userbot عبر STRING_SESSION...")
    await client.start()
    await client.run_until_disconnected()


def telethon_worker():
    try:
        asyncio.run(run_userbot())
    except Exception as e:
        print(f"Userbot stopped with error: {e}")


def main():
    threading.Thread(target=telethon_worker, daemon=True).start()

    offset = None
    print("جاري تشغيل بوت التحكم بالأزرار الشفافة...")
    while True:
        updates = tg_call("getUpdates", {"offset": offset, "timeout": 30})
        if not updates.get("ok"):
            time.sleep(2)
            continue

        for upd in updates.get("result", []):
            offset = upd["update_id"] + 1
            if "message" in upd:
                handle_message(upd["message"])
            elif "callback_query" in upd:
                handle_callback(upd["callback_query"])


if __name__ == "__main__":
    main()
