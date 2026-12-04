# bot/handlers.py
import asyncio
import os
from telegram import Update
from telegram.ext import ContextTypes
from bot import messages
from bot.keyboards import main_menu, admin_menu
from database import db
from utils.helpers import extract_urls
from config import config
from automation.sso_flow import run_sso_flow, VLESS_TEMPLATE

deployment_queue = asyncio.Queue()

def is_admin(user_id: int) -> bool:
    return user_id == config.ADMIN_ID

# ═══════════════════════════════════════════
# نظام الطابور (Queue Worker)
# ═══════════════════════════════════════════
async def queue_worker(application):
    while True:
        job = await deployment_queue.get()
        chat_id = job['chat_id']
        sso_url = job['sso_url']
        image = job['image']
        
        await application.bot.send_message(chat_id=chat_id, text="🚀 **جاري بدء التنفيذ...**")
        
        success, final_url, domain = await run_sso_flow(None, application, sso_url, image, chat_id)
        
        if success:
            vless_result = VLESS_TEMPLATE.format(domain=domain)
            await application.bot.send_message(
                chat_id=chat_id, 
                text=f"🎉 **تم النشر بنجاح!**\n\n🔗 **الرابط:**\n`{final_url}`\n\n📋 **VLESS:**\n`{vless_result}`", 
                parse_mode="Markdown"
            )
        deployment_queue.task_done()

# ═══════════════════════════════════════════
# الأوامر الأساسية
# ═══════════════════════════════════════════

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args
    
    invited_by = None
    if args and args[0].startswith("inv_"):
        try: invited_by = int(args[0].split("_")[1])
        except: pass
        
    user_data = await db.get_user(user.id)
    if not user_data:
        await db.register_user(user.id, user.username or user.first_name, invited_by)
    
    if is_admin(user.id):
        await update.message.reply_text("👋 مرحباً ADMIN", reply_markup=main_menu(True))
    else:
        await update.message.reply_text(messages.WELCOME_USER, reply_markup=main_menu(False), parse_mode="Markdown")

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("🚫 تم الإلغاء.")

# ═══════════════════════════════════════════
# معالجة الأزرار
# ═══════════════════════════════════════════

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    data = query.data
    udata = await db.get_user(user.id)

    if data == "back_main":
        await query.message.edit_text("القائمة الرئيسية:", reply_markup=main_menu(is_admin(user.id)))
        
    elif data == "my_points":
        await query.message.edit_text(f"📊 نقاطك الحالية: **{udata['points']}**", parse_mode="Markdown")
        
    elif data == "invite":
        bot_username = context.bot.username
        link = f"https://t.me/{bot_username}?start=inv_{user.id}"
        await query.message.edit_text(f"👥 شارك هذا الرابط:\n`{link}`\n\nستحصل على **3 نقاط** لكل صديق يدخل.", parse_mode="Markdown")

    elif data == "set_image":
        context.user_data['await'] = "set_image"
        current = udata['custom_image'] or config.DEFAULT_IMAGE
        await query.message.edit_text(f"🖼️ حاويتك الحالية:\n`{current}`\n\nأرسل رابط الحاوية الجديدة الآن:", parse_mode="Markdown")

    elif data == "channels":
        channels = await db.get_channels()
        if not channels:
            await query.message.edit_text("📢 لا توجد قنوات للإشتراك حالياً.")
            return
        text = "📢 **اشترك في القنوات التالية للحصول على نقاط:**\n\n"
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        kb = []
        for ch in channels:
            kb.append([InlineKeyboardButton(f"اشترك في {ch['channel_username']}", url=f"https://t.me/{ch['channel_username'].replace('@', '')}")])
        kb.append([InlineKeyboardButton("✅ تحققت من الاشتراك (احصل على نقاط)", callback_data="check_subs")])
        await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif data == "check_subs":
        # كود وهمي للتحقق (يمكنك تطويره لاحقاً)
        await db.add_points(user.id, 3)
        await query.message.edit_text("✅ تم إضافة 3 نقاط لك بنجاح!")

    elif data == "deploy":
        # التحقق من الحظر
        if udata['is_banned']:
            await query.message.edit_text("🚫 أنت محظور من استخدام البوت.")
            return
            
        # التحقق من النقاط (أول مرة مجانية)
        if udata['first_deploy'] == 1 and udata['points'] < 3:
            await query.message.edit_text("❌ ليس لديك نقاط كافية! تحتاج 3 نقاط للنشر.")
            return
            
        context.user_data['await'] = "sso_url"
        await query.message.edit_text("🚀 أرسل رابط SSO الآن (سيتم خصم 3 نقاط، أول مرة مجانية):")

    # Admin Handlers
    elif data == "admin" and is_admin(user.id):
        await query.message.edit_text("⚙️ لوحة الإدارة", reply_markup=admin_menu())
    elif data == "admin_add_channel" and is_admin(user.id):
        context.user_data['await'] = "admin_channel"
        await query.message.edit_text("أرسل يوزر القناة (مثال: @MyChannel):")
    elif data == "admin_add_points" and is_admin(user.id):
        context.user_data['await'] = "admin_add_pts"
        await query.message.edit_text("أرسل (ID النقاط) مفصولة بمسافة (مثال: 123456 10):")

# ═══════════════════════════════════════════
# معالجة الرسائل النصية
# ═══════════════════════════════════════════

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user = update.effective_user
    mode = context.user_data.get('await')

    if mode == "set_image":
        context.user_data.pop('await')
        await db.set_custom_image(user.id, text.strip())
        await update.message.reply_text("✅ تم تحديث الحاوية بنجاح.")
        return

    if mode == "sso_url":
        context.user_data.pop('await')
        urls = extract_urls(text)
        if not urls:
            await update.message.reply_text("❌ الرابط غير صالح.")
            return
            
        udata = await db.get_user(user.id)
        image = udata['custom_image'] or config.DEFAULT_IMAGE
        
        # خصم النقاط
        if udata['first_deploy'] == 0:
            await db.set_first_deploy_done(user.id)
            await update.message.reply_text("🎁 هذه أول مرة لك، النشر **مجاني**!")
        else:
            await db.deduct_points(user.id, 3)
            await update.message.reply_text("💸 تم خصم 3 نقاط.")
            
        # إضافة للطابور
        await deployment_queue.put({"chat_id": user.id, "sso_url": urls[0], "image": image})
        await update.message.reply_text(f"⏳ أنت في الطابور... (رقمك: {deployment_queue.qsize()})")
        return

    if mode == "admin_channel" and is_admin(user.id):
        context.user_data.pop('await')
        success = await db.add_channel(text.strip(), 3)
        if success: await update.message.reply_text("✅ تم إضافة القناة.")
        else: await update.message.reply_text("❌ القناة موجودة مسبقاً.")
        return

    if mode == "admin_add_pts" and is_admin(user.id):
        context.user_data.pop('await')
        try:
            uid, pts = map(int, text.split())
            await db.add_points(uid, pts)
            await update.message.reply_text("✅ تمت الإضافة.")
        except: await update.message.reply_text("❌ صيغة خاطئة.")
        return

    await update.message.reply_text("ℹ️ استخدم الأزرار للتفاعل.")
