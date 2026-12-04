# automation/sso_flow.py
import asyncio
import os
import re
import time
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

async def update_msg(msg, text):
    try:
        await msg.edit_text(text, parse_mode="Markdown")
    except Exception:
        pass

async def send_error_screenshot(page, context, chat_id, error_msg, step_name):
    """دالة جديدة: ترسل صورة للشاشة مع سبب الخطأ الدقيق"""
    try:
        img_bytes = await page.screenshot(full_page=True, timeout=5000)
        caption = f"❌ **توقف التنفيذ في مرحلة: {step_name}**\n\n🔍 **سبب الخطأ:**\n`{str(error_msg)[:800]}`"
        await context.bot.send_photo(chat_id=chat_id, photo=img_bytes, caption=caption, parse_mode="Markdown")
    except Exception as e:
        await context.bot.send_message(chat_id=chat_id, text=f"❌ خطأ في {step_name}:\n`{str(error_msg)[:500]}`", parse_mode="Markdown")

async def step1_welcome_screen(page):
    try: await page.wait_for_load_state("networkidle", timeout=8000)
    except: pass
    await page.wait_for_timeout(1500)    
    await page.keyboard.press("Enter")
    await page.keyboard.press("End")
    try:
        button = page.locator("text='I understand'")
        if await button.is_visible(timeout=2000):
            await button.click(force=True)
    except: pass

async def step2_tos_and_country(page):
    """تجاوز شروط الخدمة (TOS)"""
    try:
        dialog = page.locator("mat-dialog-container")
        if await dialog.is_visible(timeout=2000):
            await page.keyboard.press("End")
            checkbox = dialog.locator("mat-checkbox").first
            if await checkbox.count() > 0: await checkbox.click(force=True)
            else: await dialog.locator("input[type='checkbox']").first.click(force=True)
            
            agree_btn = dialog.get_by_role("button", name="Agree and continue")
            if await agree_btn.is_visible():
                for _ in range(10):
                    if await agree_btn.is_enabled():
                        await agree_btn.click(force=True)
                        break
                    await page.wait_for_timeout(300)
            await dialog.wait_for(state="hidden", timeout=5000)
    except Exception:
        pass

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
        
        # --- المرحلة 1: الدخول ---
        try:
            await update_msg(status_msg, "🔄 **جاري فتح الرابط وتسجيل الدخول...**")
            await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)
            await step1_welcome_screen(page)
            
            logged_in = False
            for _ in range(20): 
                await asyncio.sleep(1)
                if "console.cloud.google.com" in page.url.lower():
                    logged_in = True
                    break
                body = await page.locator("body").inner_text()
                if "Email or phone" in body or "Account deleted" in body:
                    raise Exception("الحساب محذوف أو الرابط غير صالح.")
                await step2_tos_and_country(page)

            if not logged_in:
                raise Exception("انتهت مهلة الدخول (لم يتم التحويل إلى Google Cloud).")
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تسجيل الدخول")
            return False, None, None, 0

        await step2_tos_and_country(page)
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]
        
        # --- المرحلة 2: تفعيل API ---
        try:
            await update_msg(status_msg, "🛠️ **جاري تفعيل Cloud Run API...**")
            api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
            await page.goto(api_url, wait_until="domcontentloaded")
            await step2_tos_and_country(page)
            
            enable_btn = page.get_by_role("button", name="Enable")
            manage_btn = page.get_by_role("button", name="Manage")
            
            await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=15000)
            if await enable_btn.is_visible():
                await enable_btn.click(force=True)
                await expect(manage_btn.or_(page.get_by_text("Disable API"))).to_be_visible(timeout=30000)
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تفعيل API")
            return False, None, None, 0

        # --- المرحلة 3: إنشاء الخدمة وتعبئة الحقول ---
        try:
            await update_msg(status_msg, "🚀 **جاري إنشاء الخدمة وتعبئة البيانات...**")
            run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
            await page.goto(run_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)
            await step2_tos_and_country(page)
            
            # 🔥 تحديد حقل الصورة بدقة عالية (بدلاً من الطريقة القديمة التي تسببت بالخطأ)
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
                    
            if not input_field:
                # محاولة احتياطية: النقر على النص وكتابة الرابط
                label = page.get_by_text("Container Image URL").first
                await label.click(force=True)
                await page.wait_for_timeout(500)
                await page.keyboard.type(image, delay=20)
            else:
                await input_field.click(force=True)
                await page.wait_for_timeout(500)
                await input_field.fill(image) # تعبئة أسرع
            
            await page.wait_for_timeout(1000)
            await step2_tos_and_country(page)
            
            await page.get_by_role("radio", name="Allow public access").click(force=True)
            await page.get_by_role("radio", name="Instance-based").click(force=True)
            try: await page.get_by_role("button", name="Hide").click(force=True, timeout=2000)
            except: pass
            
            await page.keyboard.press("End")
            await page.wait_for_timeout(500)
            await page.get_by_role("button", name="Create").click(force=True)
            
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تعبئة الحقول والإنشاء")
            return False, None, None, 0

        # --- المرحلة 4: انتظار رابط النشر ---
        try:
            await update_msg(status_msg, "⏳ **تم الإرسال، جاري انتظار رابط النشر (قد يستغرق دقيقة)...**")
            link_locator = page.locator('a[href*="run.app"]')
            await link_locator.wait_for(state="visible", timeout=180000) 
            final_url = await link_locator.get_attribute("href")
            domain = final_url.replace("https://", "").split("/")[0]
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "انتظار رابط النشر")
            return False, None, None, 0
        
        # حساب الوقت
        duration_sec = int(time.time() - start_time)
        duration_str = f"{duration_sec // 60} دقيقة و {duration_sec % 60} ثانية" if duration_sec >= 60 else f"{duration_sec} ثانية"
        
        return True, final_url, domain, duration_str
        
    except Exception as e:
        if page:
            await send_error_screenshot(page, context, chat_id, e, "خطأ غير متوقع")
        return False, None, None, 0
    finally:
        await browser.close()
