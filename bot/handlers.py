# bot/handlers.py
import asyncio
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from bot import messages
from bot.keyboards import main_menu, admin_menu
from database import db
from utils.helpers import extract_urls
from utils.logger import get_logger
from utils.error_reporter import notify_admin
from config import config
from automation.sso_flow import run_sso_flow

log = get_logger("Handlers")

def is_admin(user_id: int) -> bool:
    return user_id == config.ADMIN_ID

# ═══════════════════════════════════════════
# الأوامر الأساسية
# ═══════════════════════════════════════════

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await db.register_user(user.id, user.username or user.first_name)
    if is_admin(user.id):
        await update.message.reply_text(
            messages.WELCOME_ADMIN,
            parse_mode="Markdown",
            reply_markup=main_menu(is_admin=True),
            disable_web_page_preview=True,
        )
    else:
        await update.message.reply_text("🔒 أرسل /request باش تطلب صلاحية.")

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("ℹ️ /start - /admin - /cancel")

async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📊 البوت شغال.")

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("🚫 تم الإلغاء.")

async def request_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("✅ تم إرسال طلبك.")

# ═══════════════════════════════════════════
# Cloud Run Flow & Password Handling
# ═══════════════════════════════════════════

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id): return
    
    text = update.message.text or ""
    urls = extract_urls(text)
    if not urls: return
        
    sso_url = urls[0]
    
    # فحص كلمة السر (إذا لم يوجد password أو token)
    if "password=" not in sso_url.lower() and "token=" not in sso_url.lower():
        context.user_data['pending_sso_url'] = sso_url
        context.user_data['waiting_for_password'] = True
        await update.message.reply_text("🔐 مطلوب كلمة السر...\n\nأرسل كلمة السر هنا.")
        return
        
    await update.message.reply_text("✅ تم استلام الرابط. جاري التنفيذ الآن...")
    await process_cloud_run(update, context, sso_url)

async def handle_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get('waiting_for_password'):
        return False
        
    password = update.message.text.strip()
    sso_url = context.user_data.get('pending_sso_url')
    shot_path = context.user_data.get('password_screenshot')
    
    context.user_data['waiting_for_password'] = False
    context.user_data.pop('pending_sso_url', None)
    context.user_data.pop('password_screenshot', None)
    
    if shot_path and os.path.exists(shot_path):
        try: os.remove(shot_path)
        except: pass
        
    if "password=" not in sso_url.lower():
        if "?" in sso_url:
            sso_url += f"&password={password}"
        else:
            sso_url += f"?password={password}"
            
    await update.message.reply_text("✅ تم استلام كلمة السر. جاري التنفيذ...")
    await process_cloud_run(update, context, sso_url)
    return True

async def process_cloud_run(update: Update, context: ContextTypes.DEFAULT_TYPE, sso_url: str):
    await run_sso_flow(update, context, sso_url, config.DEFAULT_IMAGE)

# ═══════════════════════════════════════════
# ADMIN
# ═══════════════════════════════════════════

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    data = query.data

    if data == "back_main":
        if is_admin(user.id):
            await query.message.edit_text(messages.WELCOME_ADMIN, parse_mode="Markdown", reply_markup=main_menu(True))
    elif data.startswith("admin") and not is_admin(user.id):
        await query.message.reply_text("🚫 ماشي ADMIN")
    elif data == "admin":
        await query.message.edit_text("⚙️ ADMIN PANEL", reply_markup=admin_menu())
    elif data == "admin_stats":
        await query.message.edit_text("📊 الإحصائيات مازال ما تبرمجتش.")
    elif data == "admin_users":
        await query.message.edit_text("👥 المستخدمين مازال ما تبرمجوش.")
    elif data == "admin_banned":
        await query.message.edit_text("🚫 المحظورين مازال ما تبرمجوش.")
    elif data == "admin_requests":
        await query.message.edit_text("📋 الطلبات مازال ما تبرمجوش.")
    elif data == "admin_priority":
        context.user_data["await"] = "priority"
        await query.message.edit_text("⚡ أرسل ID:")
    elif data == "admin_ban":
        context.user_data["await"] = "ban"
        await query.message.edit_text("🔨 أرسل ID:")
    elif data == "admin_grant":
        context.user_data["await"] = "grant"
        await query.message.edit_text("✅ أرسل ID:")
    elif data == "admin_pause":
        context.user_data["await"] = "pause"
        await query.message.edit_text("⏸️ أرسل ID:")
    elif data == "admin_broadcast":
        context.user_data["await"] = "broadcast"
        await query.message.edit_text("📢 أرسل الرسالة:")
    elif data == "admin_stop_all":
        await db.set_global_stop(True)
        await query.message.edit_text("⛔ إيقاف للجميع", reply_markup=admin_menu())
    elif data == "admin_start_all":
        await db.set_global_stop(False)
        await query.message.edit_text("▶️ تشغيل للجميع", reply_markup=admin_menu())

async def handle_admin_input(update, context, text):
    mode = context.user_data.get("await")
    if not mode: return False
    if not is_admin(update.effective_user.id): return False
    context.user_data.pop("await", None)
    try:
        if mode == "grant":
            await db.set_access(int(text), 1)
            await update.message.reply_text(f"✅ تم تفعيل {text}")
        elif mode == "ban":
            await db.set_ban(int(text), 1)
            await update.message.reply_text(f"🚫 تم حظر {text}")
        elif mode == "priority":
            await db.set_priority(int(text), 100)
            await update.message.reply_text(f"⚡ تم زيادة {text}")
        elif mode == "broadcast":
            users = await db.get_all_users()
            sent = 0
            for u in users:
                try:
                    await context.bot.send_message(chat_id=u["user_id"], text=text)
                    sent += 1
                except Exception:
                    pass
            await update.message.reply_text(f"📢 تم الإرسال لـ {sent}")
    except Exception as e:
        await update.message.reply_text(f"❌ خطأ: {e}")
    return True
