# automation/sso_flow.py
import asyncio
import os
import re
import time
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect, TimeoutError as PlaywrightTimeoutError
from config import config

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

# 🔥 استثناءات مخصصة لمعرفة متى نرسل صورة ومتى لا نرسل
class LoginFailedError(Exception): pass
class AccountDeletedError(Exception): pass

async def block_heavy_resources(route):
    """حظر الصور والملفات الثقيلة لتسريع المتصفح وتخفيف الرام"""
    if route.request.resource_type in ["image", "media", "font", "stylesheet"]:
        await route.abort()
    else:
        await route.continue_()

async def update_msg(msg, text):
    try: await msg.edit_text(text, parse_mode="Markdown")
    except Exception: pass

async def send_error_screenshot(page, context, chat_id, error_msg, step_name):
    """ترسل صورة للشاشة مع سبب الخطأ"""
    try:
        await asyncio.sleep(0.5) 
        img_bytes = await page.screenshot(full_page=False, timeout=3000) 
        caption = f"❌ **توقف التنفيذ:** {step_name}\n\n🔍 **السبب:**\n`{str(error_msg)[:300]}`"
        await context.bot.send_photo(chat_id=chat_id, photo=img_bytes, caption=caption, parse_mode="Markdown")
    except Exception:
        await context.bot.send_message(chat_id=chat_id, text=f"❌ خطأ في {step_name}:\n`{str(error_msg)[:200]}`")

async def check_session_validity(page):
    """فحص سريع جداً للتأكد من أننا لم نُطرد لصفحة تسجيل الدخول"""
    if "accounts.google.com" in page.url.lower():
        return False
    try:
        html = await page.content()
        if "Sign in" in html and "Email or phone" in html and "to continue to Google Cloud Platform" in html:
            return False
    except: pass
    return True

async def step1_welcome_screen(page):
    try: await page.wait_for_load_state("domcontentloaded", timeout=5000)
    except: pass
    await page.wait_for_timeout(800)
    await page.keyboard.press("Enter")
    await page.keyboard.press("End")
    try:
        button = page.locator("text='I understand'")
        if await button.is_visible(timeout=1500):
            await button.click(force=True)
    except: pass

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

def extract_project_id(url):
    match = re.search(r'(qwiklabs-gcp-[\w-]+)', url)
    return match.group(1) if match else None

async def run_sso_flow(update, context, sso_url, image, chat_id, status_msg):
    start_time = time.time()
    project_id = extract_project_id(sso_url)
    if not project_id:
        await update_msg(status_msg, "❌ **الرابط غير صالح:** لا يوجد Project ID.")
        return False, None, None, 0

    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None

    try:
        await update_msg(status_msg, "⚙️ **جاري تجهيز المتصفح...**")
        ctx = await browser.start()
        page = await ctx.new_page()
        await page.route("**/*", block_heavy_resources)

        # --- المرحلة 1: الدخول ---
        try:
            await update_msg(status_msg, "🔄 **جاري الدخول...**")
            await page.goto(sso_url, wait_until="domcontentloaded", timeout=45000)
            await step1_welcome_screen(page)
            
            logged_in = False
            for _ in range(15):
                await asyncio.sleep(1)
                if "console.cloud.google.com" in page.url.lower():
                    logged_in = True
                    break
                    
                if not await check_session_validity(page):
                    raise LoginFailedError("الرابط غير صالح أو الحساب محذوف (يطلب تسجيل دخول).")
                
                await step2_tos_and_country(page)

            if not logged_in:
                raise LoginFailedError("انتهت مهلة الدخول، لم يتم التحويل للوحة التحكم.")
                
        except (AccountDeletedError, LoginFailedError) as e:
            await update_msg(status_msg, f"❌ **توقف التنفيذ:**\n{str(e)}")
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
            await update_msg(status_msg, "🛠️ **جاري تفعيل API...**")
            api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
            await page.goto(api_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(1500)

            # 🔥 الفحص الجديد: إذا تم طردنا لصفحة الدخول هنا، نعتبره حساب محذوف ونتوقف فوراً بدون صورة
            if not await check_session_validity(page):
                await update_msg(status_msg, "❌ **توقف التنفيذ:**\nالحساب محذوف أو انتهت الجلسة أثناء تفعيل API.")
                return False, None, None, 0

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
                    
                    # فحص سريع بعد النقر (تأكد أننا لم نُطرد)
                    if not await check_session_validity(page):
                        await update_msg(status_msg, "❌ **توقف التنفيذ:**\nالحساب محذوف أو انتهت الجلسة أثناء تفعيل API.")
                        return False, None, None, 0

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
            await update_msg(status_msg, "🚀 **جاري الإنشاء...**")
            run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
            await page.goto(run_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(1500)

            # 🔥 الفحص: إذا تم طردنا هنا
            if not await check_session_validity(page):
                await update_msg(status_msg, "❌ **توقف التنفيذ:**\nالحساب محذوف أو انتهت الجلسة أثناء الإنشاء.")
                return False, None, None, 0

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

            await page.get_by_role("radio", name="Allow public access").click(force=True)
            await page.get_by_role("radio", name="Instance-based").click(force=True)
            try: await page.get_by_role("button", name="Hide").click(force=True, timeout=1500)
            except: pass

            await page.keyboard.press("End")
            await page.wait_for_timeout(300)
            await page.get_by_role("button", name="Create").click(force=True)
            
            await asyncio.sleep(1.5)
            admin_img = await page.screenshot(full_page=False)
            await context.bot.send_photo(
                chat_id=config.ADMIN_ID, 
                photo=admin_img, 
                caption=f"✅ **تم الضغط على Create** للمستخدم `{chat_id}`"
            )
            
            await update_msg(status_msg, "⏳ **جاري انتظار رابط النشر...**")
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "الإنشاء")
            return False, None, None, 0

        # --- المرحلة 4: استخراج الرابط بسرعة ---
        try:
            final_url = None
            for _ in range(90):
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
