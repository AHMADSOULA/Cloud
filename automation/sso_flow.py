# automation/sso_flow.py
import asyncio
import os
import re
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect, TimeoutError as PlaywrightTimeoutError

log = get_logger("SSOFlow")

# القوالب الخاصة بصديقك
VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

async def handle_error(page, context, chat_id, step_name, error_msg):
    safe_error = str(error_msg)[:900] + "\n... (تم تقصير الرسالة)" if len(str(error_msg)) > 800 else str(error_msg)
    shot_path = f"/tmp/err_{step_name}_{chat_id}.png"
    try:
        await page.screenshot(path=shot_path, full_page=True)
        await context.bot.send_message(
            chat_id=chat_id, 
            text=f"❌ حدث خطأ في مرحلة:\n**{step_name}**\n\nتفاصيل الخطأ:\n`{safe_error}`",
            parse_mode="Markdown"
        )
        with open(shot_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
        if os.path.exists(shot_path): os.remove(shot_path)
    except Exception as e:
        await context.bot.send_message(chat_id=chat_id, text=f"❌ حدث خطأ قاتل وما كدرت اخذ سكرين: {str(e)}")

def extract_project_id(url):
    match = re.search(r'(qwiklabs-gcp-[\w-]+)', url)
    return match.group(1) if match else None

def extract_domain_from_service_url(service_url: str) -> str:
    s = (service_url or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()

# ═══════════════════════════════════════════
# الخطوات الخمسة (نسخة طبق الأصل من GC.py)
# ═══════════════════════════════════════════

async def step1_welcome_screen(page):
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(2000)    
    await page.keyboard.press("Enter")
    try:
        button = page.locator("text='I understand'")
        if await button.is_visible(timeout=3000):
            await button.click(force=True)
    except:
        pass
    await page.wait_for_load_state("networkidle")

async def step2_tos_and_country(page):
    """دالة الموافقة على الشروط - يتم استدعاؤها في كل صفحة لتجنب الحجب"""
    agree_btn = page.get_by_role("button", name="Agree and continue")
    try:
        if await agree_btn.is_visible(timeout=4000):
            log.info("⏳ تم اكتشاف نافذة الشروط، جاري الموافقة...")
            checkboxes = page.get_by_role("checkbox")
            if await checkboxes.count() >= 2:
                await checkboxes.nth(0).click(force=True)
                await asyncio.sleep(1)
                await checkboxes.nth(1).click(force=True)
            await agree_btn.click(force=True)
            await page.wait_for_load_state("domcontentloaded")
            await page.wait_for_timeout(1000)
    except Exception:
        pass # الشروط غير موجودة، نكمل

async def step3_enable_api(page, project_id, authuser):
    api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
    await page.goto(api_url, wait_until="domcontentloaded")
    
    # 🔥 فحص الشروط هنا لحل المشكلة في صورتك
    await step2_tos_and_country(page)
    await page.wait_for_timeout(1000)
    
    enable_btn = page.get_by_role("button", name="Enable")
    manage_btn = page.get_by_role("button", name="Manage")
    disable_btn = page.get_by_text("Disable API") 
    
    try:
        await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=20000)
        if await enable_btn.is_visible():
            await enable_btn.click(force=True)
            await expect(manage_btn.or_(disable_btn)).to_be_visible(timeout=60000)
        elif await manage_btn.is_visible():
            pass 
    except Exception as e:
        raise Exception(f"عطل في إيجاد زر تفعيل الـ API: {str(e)}")

async def step4_create_cloud_run(page, project_id, authuser, image):
    run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
    await page.goto(run_url, wait_until="domcontentloaded")
    await page.wait_for_timeout(5000)
    
    # 🔥 فحص الشروط هنا أيضاً
    await step2_tos_and_country(page)
    
    try:
        label = page.get_by_text("Container Image URL").first
        await label.click(force=True)
        await page.wait_for_timeout(500)
        await page.keyboard.type(image, delay=50)
    except Exception as e:
        raise Exception(f"فشل في الضغط وكتابة الرابط: {str(e)}")
    
    await page.wait_for_timeout(3000)
    
    try:
        # 🔥 فحص الشروط قبل اختيار الإعدادات
        await step2_tos_and_country(page)
        
        await page.get_by_role("radio", name="Allow public access").click(force=True)
        await page.get_by_role("radio", name="Instance-based").click(force=True)
        try:
            await page.get_by_role("button", name="Hide").click(force=True, timeout=2000)
        except:
            pass
        await page.keyboard.press("End")
        await page.wait_for_timeout(1000)
        create_btn = page.get_by_role("button", name="Create")
        await create_btn.click(force=True)
    except Exception as e:
        raise Exception(f"فشل في اختيار الإعدادات أو ضغط Create: {str(e)}")

async def step5_get_deployed_url(page):
    link_locator = page.locator('a[href*="run.app"]')
    await link_locator.wait_for(state="visible", timeout=120000) 
    final_url = await link_locator.get_attribute("href")
    return final_url

# ═══════════════════════════════════════════
# الدالة الرئيسية
# ═══════════════════════════════════════════

async def run_sso_flow(update, context, sso_url, image):
    chat_id = update.effective_chat.id
    project_id = extract_project_id(sso_url)
    if not project_id:
        await context.bot.send_message(chat_id=chat_id, text="❌ Project ID في الرابط.")
        return

    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None

    try:
        ctx = await browser.start()
        page = await ctx.new_page()
        
        # رسالة البداية
        await context.bot.send_message(chat_id=chat_id, text="⏳𝙡𝙚𝙩 𝙢𝙚 𝙨𝙚𝙚 𝙬𝙝𝙖𝙩 𝙄 𝙘𝙖𝙣 𝙙𝙤...")
        
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)
        
        # الخطوة 1
        await context.bot.send_message(chat_id=chat_id, text="🔄 𝙎𝙩𝙚𝙥 𝙤𝙣𝙚...")
        await step1_welcome_screen(page)
        
        await context.bot.send_message(chat_id=chat_id, text="⏳𝙩𝙖𝙠𝙞𝙣𝙜 𝙖 𝙘𝙞𝙜𝙖𝙧𝙚𝙩𝙩𝙚 𝙛𝙞𝙧𝙨𝙩...")
        
        # انتظار الداشبورد
        try:
            await page.wait_for_url(re.compile(r".*(/home/dashboard|/dashboard).*"), timeout=45000)
        except PlaywrightTimeoutError:
            try:
                body_text = await page.locator("body").inner_text()
                if "Account deleted" in body_text or "تم حذف الحساب" in body_text:
                    raise Exception("الحساب محذوف أو تم إغلاقه.")
            except: pass
            raise
        
        current_qs = parse_qs(urlparse(page.url).query)
        authuser = current_qs.get('authuser', ['1'])[0]
        
        # الخطوة 2
        await context.bot.send_message(chat_id=chat_id, text=f"🔄𝙉𝙤𝙬 𝙨𝙩𝙚𝙥 𝙩𝙬𝙤...")
        await step2_tos_and_country(page)
        
        # الخطوة 3
        await context.bot.send_message(chat_id=chat_id, text="🔄 𝙎𝙩𝙚𝙥 𝙩𝙝𝙧𝙚𝙚 𝙖𝙨 𝙛𝙖𝙨𝙩 𝙖𝙨 𝙄 𝙘𝙖𝙣 𝙗𝙧𝙤 ...")
        await step3_enable_api(page, project_id, authuser)
        
        # الخطوة 4
        await context.bot.send_message(chat_id=chat_id, text="🔄 𝙣𝙤𝙬 𝙩𝙝𝙚 𝙧𝙚𝙖𝙡 𝙟𝙤𝙗: 𝙎𝙩𝙚𝙥 𝙛𝙤𝙪𝙧...")
        await step4_create_cloud_run(page, project_id, authuser, image)
        
        # الخطوة 5
        await context.bot.send_message(chat_id=chat_id, text="⏳𝙬𝙖𝙞𝙩, 𝙟𝙪𝙨𝙩 𝙤𝙣𝙚 𝙘𝙞𝙜𝙖𝙧𝙚𝙩𝙩𝙚...")
        final_url = await step5_get_deployed_url(page)        
        domain = extract_domain_from_service_url(final_url)
        
        # الرسالة النهائية (مطابقة تماماً لصديقك)
        await context.bot.send_message(chat_id=chat_id, text=f"✅ **𝙃𝙚𝙧𝙚 𝙮𝙤𝙪 𝙜𝙤 𝙗𝙧𝙤**\n\n 𝙙𝙤𝙢𝙖𝙞𝙣 :\n {final_url}")
        
        vless_result = VLESS_TEMPLATE.format(domain=domain)
        await context.bot.send_message(chat_id=chat_id, text=f"🔗 {vless_result}")
        
    except PlaywrightTimeoutError as e:
        if page:
            await handle_error(page, context, chat_id, "انتهى وقت الانتظار (Timeout)", "تأخر التحويل، قد يكون الحساب محذوفاً أو الرابط غير صالح.")
        else:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ Timeout: {str(e)[:500]}")
    except Exception as e:
        if page:
            await handle_error(page, context, chat_id, "خطأ عام", str(e))
        else:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ Error: {str(e)[:500]}")
    finally:
        await browser.close()
