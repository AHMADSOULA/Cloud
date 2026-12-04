# bot/handlers.py
# ... (باقي الكود كما هو)

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = update.message.text or ""
    urls = extract_urls(text)
    if not urls: return
        
    sso_url = urls[0]
    
    # 🔥 إذا كان الرابط يحتوي على token، يكمل مباشرة.
    # إذا لم يكن يحتوي على token أو password، يطلب كلمة السر.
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
        
    # 🔥 إضافة كلمة السر للرابط
    if "password=" not in sso_url.lower():
        if "?" in sso_url:
            sso_url += f"&password={password}"
        else:
            sso_url += f"?password={password}"
            
    await update.message.reply_text("✅ تم استلام كلمة السر. جاري التنفيذ...")
    await process_cloud_run(update, context, sso_url)
    return True

# ... (باقي الكود كما هو)
