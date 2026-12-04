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
    """تحديث رسالة التقدم بدلاً من إرسال رسائل جديدة (أسرع وأنظف)"""
    try:
        await msg.edit_text(text, parse_mode="Markdown")
    except Exception:
        pass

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
    start_time = time.time() # بدء حساب الوقت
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
                await update_msg(status_msg, "❌ **توقف:** الحساب محذوف أو الرابط غير صالح.")
                return False, None, None, 0
            await step2_tos_and_country(page)

        if not logged_in:
            await update_msg(status_msg, "❌ **توقف:** انتهت مهلة الدخول.")
            return False, None, None, 0

        await step2_tos_and_country(page)
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]
        
        await update_msg(status_msg, "🛠️ **جاري تفعيل Cloud Run API...**")
        api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
        await page.goto(api_url, wait_until="domcontentloaded")
        await step2_tos_and_country(page)
        
        enable_btn = page.get_by_role("button", name="Enable")
        manage_btn = page.get_by_role("button", name="Manage")
        try:
            await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=10000)
            if await enable_btn.is_visible():
                await enable_btn.click(force=True)
                await expect(manage_btn.or_(page.get_by_text("Disable API"))).to_be_visible(timeout=30000)
        except: pass
            
        await update_msg(status_msg, "🚀 **جاري إنشاء الخدمة وتعبئة البيانات...**")
        run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
        await page.goto(run_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(2500)
        await step2_tos_and_country(page)
        
        try:
            label = page.get_by_text("Container Image URL").first
            await label.click(force=True)
            await page.wait_for_timeout(300)
            await page.keyboard.type(image, delay=10)
        except Exception as e:
            await update_msg(status_msg, f"❌ **خطأ في التعبئة:** {str(e)[:100]}")
            return False, None, None, 0
        
        await page.wait_for_timeout(1000)
        await step2_tos_and_country(page)
        
        await page.get_by_role("radio", name="Allow public access").click(force=True)
        await page.get_by_role("radio", name="Instance-based").click(force=True)
        try: await page.get_by_role("button", name="Hide").click(force=True, timeout=2000)
        except: pass
        
        await page.keyboard.press("End")
        await page.wait_for_timeout(500)
        await page.get_by_role("button", name="Create").click(force=True)
        
        await update_msg(status_msg, "⏳ **تم الإرسال، جاري انتظار رابط النشر (قد يستغرق دقيقة)...**")
        
        link_locator = page.locator('a[href*="run.app"]')
        await link_locator.wait_for(state="visible", timeout=180000) 
        final_url = await link_locator.get_attribute("href")
        domain = final_url.replace("https://", "").split("/")[0]
        
        # حساب الوقت
        duration_sec = int(time.time() - start_time)
        duration_str = f"{duration_sec // 60} دقيقة و {duration_sec % 60} ثانية" if duration_sec >= 60 else f"{duration_sec} ثانية"
        
        return True, final_url, domain, duration_str
        
    except Exception as e:
        await update_msg(status_msg, f"❌ **خطأ غير متوقع:** {str(e)[:100]}")
        return False, None, None, 0
    finally:
        await browser.close()
