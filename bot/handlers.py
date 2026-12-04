# bot/handlers.py
import asyncio
from telegram import Update
from telegram.ext import ContextTypes
from bot import messages
from bot.keyboards import main_menu, admin_menu, channels_menu
from database import db
from utils.helpers import extract_urls
from config import config
from automation.sso_flow import run_sso_flow, VLESS_TEMPLATE

deployment_queue = asyncio.Queue()

def is_admin(user_id: int) -> bool:
    return user_id == config.ADMIN_ID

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
    """دالة إلغاء العملية الحالية - تمت إضافتها لحل مشكلة Railway"""
    context.user_data.clear()
    await update.message.reply_text("🚫 تم إلغاء العملية الحالية بنجاح.")

# ═══════════════════════════════════════════
# نظام الطابور (Queue Worker)
# ═══════════════════════════════════════════
async def queue_worker(application):
    while True:
        job = await deployment_queue.get()
        chat_id = job['chat_id']
        sso_url = job['sso_url']
        image = job['image']
        
        # إرسال رسالة أولية سيتم تعديلها باستمرار
        status_msg = await application.bot.send_message(chat_id=chat_id, text="⏳ **جاري بدء التنفيذ...**", parse_mode="Markdown")
        
        success, final_url, domain, duration = await run_sso_flow(None, application, sso_url, image, chat_id, status_msg)
        
        if success:
            # 🔥 خصم النقاط فقط عند النجاح
            udata = await db.get_user(chat_id)
            if udata['first_deploy'] == 0:
                await db.set_first_deploy_done(chat_id)
                final_text = (
                    f"✅ **تم النشر بنجاح!**\n\n"
                    f"⏱️ **الوقت المستغرق:** {duration}\n\n"
                    f"🔗 **الرابط:**\n`{final_url}`\n\n"
                    f"📋 **رابط VLESS:**\n`{VLESS_TEMPLATE.format(domain=domain)}`\n\n"
                    f"🎁 **(هذه أول مرة لك، النشر مجاني!)**"
                )
            else:
                await db.deduct_points(chat_id, 3)
                final_text = (
                    f"✅ **تم النشر بنجاح!**\n\n"
                    f"⏱️ **الوقت المستغرق:** {duration}\n\n"
                    f"🔗 **الرابط:**\n`{final_url}`\n\n"
                    f"📋 **رابط VLESS:**\n`{VLESS_TEMPLATE.format(domain=domain)}`\n\n"
                    f"💸 تم خصم 3 نقاط من رصيدك."
                )
            
            await application.bot.edit_message_text(chat_id=chat_id, message_id=status_msg.message_id, text=final_text, parse_mode="Markdown")
        
        deployment_queue.task_done()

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

    # ═══════════════════════════════════════════
    # قسم القنوات
    # ═══════════════════════════════════════════
    elif data == "channels":
        channels = await db.get_unclaimed_channels(user.id)
        if not channels:
            await query.message.edit_text("✅ **لقد اشتركت في جميع القنوات وحصلت على نقاطها!**", reply_markup=main_menu(is_admin(user.id)))
            return
        
        text = "📢 **اشترك في القنوات التالية للحصول على نقاط:**\n\n*(اضغط على اشترك ثم تحققت)*"
        kb = channels_menu(channels, context.bot.username)
        await query.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")

    elif data.startswith("check_sub:"):
        ch_id = int(data.split(":")[1])
        channel = await db.get_channel_by_id(ch_id)
        if not channel:
            await query.answer("❌ خطأ في القناة.", show_alert=True)
            return
            
        try:
            # التحقق الحقيقي من الاشتراك
            member = await context.bot.get_chat_member(chat_id=channel['channel_username'], user_id=user.id)
            if member.status in ['member', 'administrator', 'creator']:
                # منح النقاط وتسجيل القناة
                await db.claim_channel(user.id, ch_id, channel['points'])
                await query.answer(f"✅ تم التحقق! حصلت على {channel['points']} نقاط.", show_alert=True)
                
                # تحديث القائمة
                channels = await db.get_unclaimed_channels(user.id)
                if not channels:
                    await query.message.edit_text("✅ **لقد اشتركت في جميع القنوات!**", reply_markup=main_menu(is_admin(user.id)))
                else:
                    kb = channels_menu(channels, context.bot.username)
                    await query.message.edit_reply_markup(reply_markup=kb)
            else:
                await query.answer("❌ لم تشترك في القناة بعد! اشترك أولاً.", show_alert=True)
        except Exception as e:
            await query.answer("❌ تأكد أن البوت مشرف في القناة أو أن القناة عامة.", show_alert=True)

    # ═══════════════════════════════════════════
    # النشر
    # ═══════════════════════════════════════════
    elif data == "deploy":
        if udata['is_banned']:
            await query.message.edit_text("🚫 أنت محظور من استخدام البوت.")
            return
            
        # التحقق من النقاط (إلا إذا كانت أول مرة)
        if udata['first_deploy'] == 1 and udata['points'] < 3:
            await query.message.edit_text("❌ ليس لديك نقاط كافية! تحتاج 3 نقاط للنشر.\n\nيمكنك جمع النقاط من القنوات أو الدعوات.")
            return
            
        context.user_data['await'] = "sso_url"
        await query.message.edit_text("🚀 **أرسل رابط SSO الآن**\n*(سيتم وضعك في الطابور)*:", parse_mode="Markdown")

    # Admin Handlers
    elif data == "admin" and is_admin(user.id):
        await query.message.edit_text("⚙️ لوحة الإدارة", reply_markup=admin_menu())
    elif data == "admin_add_channel" and is_admin(user.id):
        context.user_data['await'] = "admin_channel"
        await query.message.edit_text("أرسل يوزر القناة مع @ (مثال: @MyChannel):")
    elif data == "admin_broadcast" and is_admin(user.id):
        context.user_data['await'] = "admin_broadcast"
        await query.message.edit_text("📢 أرسل الرسالة المراد إرسالها للجميع:")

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
        await update.message.reply_text("✅ تم تحديث حاويتك بنجاح.")
        return

    if mode == "sso_url":
        context.user_data.pop('await')
        urls = extract_urls(text)
        if not urls:
            await update.message.reply_text("❌ الرابط غير صالح.")
            return
            
        udata = await db.get_user(user.id)
        image = udata['custom_image'] or config.DEFAULT_IMAGE
        
        # إضافة للطابور
        await deployment_queue.put({"chat_id": user.id, "sso_url": urls[0], "image": image})
        await update.message.reply_text(f"⏳ **تم إضافتك للطابور بنجاح.**\nموقعك: {deployment_queue.qsize()}", parse_mode="Markdown")
        return

    if mode == "admin_channel" and is_admin(user.id):
        context.user_data.pop('await')
        success = await db.add_channel(text.strip(), 3)
        if success: await update.message.reply_text("✅ تم إضافة القناة (3 نقاط للاشتراك).")
        else: await update.message.reply_text("❌ القناة موجودة مسبقاً.")
        return

    if mode == "admin_broadcast" and is_admin(user.id):
        context.user_data.pop('await')
        users = await db.get_all_users()
        sent = 0
        for u in users:
            try:
                await context.bot.send_message(chat_id=u["user_id"], text=f"📢 **إعلان:**\n\n{text}", parse_mode="Markdown")
                sent += 1
            except: pass
        await update.message.reply_text(f"✅ تم الإرسال لـ {sent} مستخدم.")
        return

    await update.message.reply_text("ℹ️ استخدم الأزرار للتفاعل.")
