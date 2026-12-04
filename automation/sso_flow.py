# automation/sso_flow.py
import asyncio
import os
import re
import time
from urllib.parse import urlparse, parse_qs, unquote
from utils.logger import get_logger
from playwright.async_api import expect, TimeoutError as PlaywrightTimeoutError
from config import config

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

# 🔥 استثناء مخصص لاكتشاف الحساب المحذوف
class AccountExpiredError(Exception): pass
class OtherLoginError(Exception): pass

async def block_heavy_resources(route):
    if route.request.resource_type in ["image", "media", "font", "stylesheet"]:
        await route.abort()
    else:
        await route.continue_()

async def update_msg(msg, text, parse_mode="HTML"):
    try: 
        await msg.edit_text(text, parse_mode=parse_mode)
    except Exception: 
        pass

async def send_error_screenshot(page, context, chat_id, error_msg, step_name):
    try:
        await asyncio.sleep(0.5) 
        img_bytes = await page.screenshot(full_page=False, timeout=3000) 
        caption = f"❌ <b>توقف التنفيذ:</b> {step_name}\n\n🔍 <b>السبب:</b>\n<code>{str(error_msg)[:300]}</code>"
        await context.bot.send_photo(chat_id=chat_id, photo=img_bytes, caption=caption, parse_mode="HTML")
    except Exception:
        await context.bot.send_message(chat_id=chat_id, text=f"❌ خطأ في {step_name}:\n{str(error_msg)[:200]}", parse_mode="HTML")

async def admin_shot(page, context, step_name):
    try:
        img_bytes = await page.screenshot(full_page=False, timeout=3000)
        await context.bot.send_photo(
            chat_id=config.ADMIN_ID, 
            photo=img_bytes, 
            caption=f"📸 <b>مرحلة:</b> {step_name}", 
            parse_mode="HTML"
        )
    except Exception:
        pass

def extract_project_id(url):
    match = re.search(r'(qwiklabs-gcp-[\w-]+)', url)
    return match.group(1) if match else None

def get_current_domain(page):
    try: return urlparse(page.url).netloc.lower()
    except: return ""

# 🔥 الدالة المطورة: تبحث عن الخطأ كعنصر مرئي بدلاً من نص الصفحة
async def check_google_error(page):
    try:
        # قائمة برسائل الخطأ المحتملة (بالإنجليزية والعربية)
        errors = [
            page.locator('text="Couldn\'t find your Google Account"'),
            page.locator('text="تعذر العثور على حسابك في Google"'),
            page.locator('text="Your account has been disabled"'),
            page.locator('text="Account deleted"'),
            page.locator('text="تم حذف الحساب"')
        ]
        # نفحص لمدة 0.5 ثانية فقط لكل رسالة
        for err in errors:
            if await err.first.is_visible(timeout=500):
                return True
    except:
        pass
    return False

async def step2_tos_and_country(page):
    dialog = page.locator("mat-dialog-container")
    try:
        if await dialog.is_visible(timeout=3000):
            await page.evaluate("""
                const dialog = document.querySelector('mat-dialog-container');
                if (dialog) {
                    const content = dialog.querySelector('.mat-mdc-dialog-content');
                    if (content) content.scrollTop = content.scrollHeight;
                }
            """)
            await asyncio.sleep(0.5)
            try:
                checkbox = dialog.get_by_role("checkbox")
                if await checkbox.count() > 0:
                    await checkbox.first.click(force=True)
                else:
                    await dialog.locator("text='I agree'").first.click(force=True)
            except: pass
            await asyncio.sleep(1)
            agree_btn = dialog.get_by_role("button", name=re.compile("Agree and continue", re.I))
            if await agree_btn.count() > 0:
                try: await expect(agree_btn).to_be_enabled(timeout=3000)
                except: pass
                await agree_btn.click(force=True)
            await dialog.wait_for(state="hidden", timeout=8000)
            await asyncio.sleep(0.5) 
    except Exception: pass

async def run_sso_flow(update, context, sso_url, image, chat_id, status_msg, user_context):
    start_time = time.time()
    project_id = extract_project_id(sso_url)
    if not project_id:
        await update_msg(status_msg, "❌ <b>الرابط غير صالح:</b> لا يوجد Project ID.")
        return False, None, None, 0

    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None

    try:
        await update_msg(status_msg, "⚙️ <b>جاري تجهيز المتصفح...</b>")
        ctx = await browser.start()
        page = await ctx.new_page()
        await page.route("**/*", block_heavy_resources)

        # --- المرحلة 1: الدخول ---
        try:
            await update_msg(status_msg, "🔄 <b>جاري فتح الرابط...</b>")
            await page.goto(sso_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(3000)

            if "accounts.google.com" in get_current_domain(page):
                # 1. الإيميل يتملأ تلقائياً، نضغط Next فقط
                next_btn = page.get_by_role("button", name=re.compile("Next", re.I))
                if await next_btn.is_visible(timeout=5000):
                    await update_msg(status_msg, "⏭️ <b>جاري التحقق من الإيميل...</b>")
                    await next_btn.click()
                    
                    # انتظار قصير جداً لظهور الخطأ (أقل من ثانية)
                    await page.wait_for_timeout(1500)
                    await admin_shot(page, context, "بعد الضغط على Next (الإيميل)")

                    # 🔥 الفحص الفوري: هل ظهرت رسالة (حساب غير موجود)؟
                    if await check_google_error(page):
                        raise AccountExpiredError()

                # 2. انتظار صفحة كلمة السر أو رسالة الخطأ
                pwd_input = page.locator('input[type="password"]')
                password_shown = False
                
                for _ in range(15): # فحص كل ثانية
                    await asyncio.sleep(1)
                    if await check_google_error(page):
                        raise AccountExpiredError()
                    if await pwd_input.is_visible():
                        password_shown = True
                        break
                
                if password_shown:
                    await admin_shot(page, context, "صفحة كلمة السر ظهرت")
                    pwd_match = re.search(r'password=([^&]+)', sso_url)
                    pwd = pwd_match.group(1) if pwd_match else None

                    if not pwd:
                        user_context.user_data['password_event'] = asyncio.Event()
                        user_context.user_data['waiting_for_password'] = True
                        user_context.user_data['password_value'] = None
                        
                        await update_msg(status_msg, "🔐 <b>مطلوب كلمة السر...</b>\n\nأرسل كلمة السر هنا.")
                        
                        try:
                            await asyncio.wait_for(user_context.user_data['password_event'].wait(), timeout=180)
                        except asyncio.TimeoutError:
                            raise OtherLoginError("انتهت مهلة انتظار كلمة السر (3 دقائق).")
                            
                        pwd = user_context.user_data.get('password_value')
                        user_context.user_data['waiting_for_password'] = False
                        await update_msg(status_msg, "✅ <b>تم استلام كلمة السر، جاري الدخول...</b>")

                    if pwd:
                        await pwd_input.fill(pwd)
                        await page.wait_for_timeout(500)
                        next_btn_pwd = page.get_by_role("button", name=re.compile("Next", re.I))
                        if await next_btn_pwd.is_visible():
                            await next_btn_pwd.click()
                        else:
                            await page.keyboard.press("Enter")
                        
                        await page.wait_for_timeout(3000)
                        await admin_shot(page, context, "بعد إدخال كلمة السر")
                        
                        if await check_google_error(page):
                            raise AccountExpiredError()

            # 3. التحقق النهائي من الدخول
            await update_msg(status_msg, "⏳ <b>جاري التحقق من لوحة التحكم...</b>")
            logged_in = False
            for _ in range(20):
                await asyncio.sleep(1)
                
                if await check_google_error(page):
                    raise AccountExpiredError()

                domain = get_current_domain(page)
                if "console.cloud.google.com" == domain:
                    logged_in = True
                    await admin_shot(page, context, "تم الدخول إلى Google Cloud")
                    break
                
                if "accounts.google.com" == domain:
                    await step2_tos_and_country(page)

            if not logged_in:
                raise OtherLoginError("انتهت المهلة أو أن كلمة السر غير صحيحة.")
                
        except AccountExpiredError:
            # 🔥 الرسالة المخصصة التي طلبتها (كبيرة وواضحة جداً)
            error_html = (
                "🚨 <b><u>تنبيه هام جداً:</u></b> 🚨\n\n"
                "<b><i>لقد انتهت صلاحية حساب وتم حذفه يرجى اعادة ارسال حساب جديد وغير منتهي صلاحية لي يشتغل معك بوت ونشر cloud run</i></b>"
            )
            await update_msg(status_msg, error_html, parse_mode="HTML")
            return False, None, None, 0
            
        except OtherLoginError as e:
            error_html = f"<b><u>❌ توقف التنفيذ في مرحلة الدخول:</u></b>\n\n<b><i><code>{str(e)}</code></i></b>"
            await update_msg(status_msg, error_html, parse_mode="HTML")
            return False, None, None, 0
            
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تسجيل الدخول")
            return False, None, None, 0

        await step2_tos_and_country(page)
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]

        # --- المرحلة 2: تفعيل API ---
        api_success = False
        try:
            await update_msg(status_msg, "🛠️ <b>جاري تفعيل API...</b>")
            api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
            await page.goto(api_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2000)
            await admin_shot(page, context, "صفحة تفعيل الـ API")

            for attempt in range(3):
                await step2_tos_and_country(page)
                manage_btn = page.get_by_role("button", name="Manage")
                disable_text = page.get_by_text("Disable API")
                
                if await manage_btn.is_visible(timeout=1500) or await disable_text.is_visible(timeout=1000):
                    api_success = True
                    break

                enable_btn = page.get_by_role("button", name="Enable")
                if await enable_btn.is_visible(timeout=4000):
                    await enable_btn.click(force=True)
                    await page.wait_for_timeout(2000)
                    await admin_shot(page, context, "بعد الضغط على زر Enable")
                    
                    error_dialog = page.locator("mat-dialog-container", has_text="Error enabling API")
                    if await error_dialog.is_visible(timeout=2000):
                        await error_dialog.get_by_role("button", name="Close").click(force=True)
                        await page.wait_for_timeout(500)
                        continue 
                    try:
                        await expect(manage_btn.or_(disable_text)).to_be_visible(timeout=10000)
                        api_success = True
                        break
                    except: pass 
                await page.wait_for_timeout(1000)
                
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تفعيل API")
            return False, None, None, 0

        if not api_success:
            await send_error_screenshot(page, context, chat_id, "فشل تفعيل API.", "تفعيل API")
            return False, None, None, 0

        # --- المرحلة 3: إنشاء الخدمة ---
        try:
            await update_msg(status_msg, "🚀 <b>جاري الإنشاء...</b>")
            run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
            await page.goto(run_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2500)

            await step2_tos_and_country(page)

            input_field = None
            locators = [
                page.locator('input[aria-label="Container Image URL"]'),
                page.get_by_role("textbox", name="Container Image URL"),
                page.locator('mat-form-field', has_text="Container Image URL").locator('input')
            ]
            for loc in locators:
                if await loc.count() > 0 and await loc.first.is_visible():
                    input_field = loc.first
                    break

            if input_field: 
                await input_field.fill(image)
            else:
                label = page.get_by_text("Container Image URL").first
                await label.click(force=True)
                await page.wait_for_timeout(300)
                await page.keyboard.type(image, delay=10)

            await page.wait_for_timeout(500)
            await step2_tos_and_country(page)
            await admin_shot(page, context, "صفحة الإنشاء بعد تعبئة الحقل")

            await page.get_by_role("radio", name="Allow public access").click(force=True)
            await page.get_by_role("radio", name="Instance-based").click(force=True)
            try: await page.get_by_role("button", name="Hide").click(force=True, timeout=1500)
            except: pass

            await page.keyboard.press("End")
            await page.wait_for_timeout(300)
            await page.get_by_role("button", name="Create").click(force=True)
            
            await page.wait_for_timeout(2000)
            await admin_shot(page, context, "بعد الضغط على Create")
            await update_msg(status_msg, "⏳ <b>جاري انتظار رابط النشر...</b>")
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "الإنشاء")
            return False, None, None, 0

        # --- المرحلة 4: استخراج الرابط ---
        try:
            final_url = None
            for _ in range(120):
                await asyncio.sleep(1)
                try:
                    html = await page.content()
                    match = re.search(r'https://([a-zA-Z0-9-]+\.run\.app)', html)
                    if match:
                        final_url = match.group(0)
                        domain = match.group(1)
                        break
                except: pass
                
            if not final_url:
                raise Exception("انتهت المهلة ولم يظهر الرابط.")
                
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "انتظار الرابط")
            return False, None, None, 0

        duration_sec = int(time.time() - start_time)
        duration_str = f"{duration_sec // 60} د و {duration_sec % 60} ث" if duration_sec >= 60 else f"{duration_sec} ثانية"
        return True, final_url, domain, duration_str

    except Exception as e:
        if page:
            await send_error_screenshot(page, context, chat_id, e, "خطأ غير متوقع")
        return False, None, None, 0
    finally:
        if page: await page.close()
        await browser.close()
