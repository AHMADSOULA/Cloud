# تأكد أن هذه الدالة موجودة في ملف bot/handlers.py داخل دالة handle_text
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user = update.effective_user

    # 🔥 التحقق أولاً: هل البوت ينتظر كلمة سر من المستخدم؟
    if context.user_data.get('waiting_for_password'):
        context.user_data['password_value'] = text.strip()
        context.user_data['waiting_for_password'] = False
        
        # إيقاظ المتصفح ليكمل العملية
        if 'password_event' in context.user_data:
            context.user_data['password_event'].set()
            
        await update.message.reply_text("✅ تم استلام كلمة السر. جاري إكمال العملية...")
        return

    # ... باقي الكود
