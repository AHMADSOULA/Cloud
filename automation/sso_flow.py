# automation/sso_flow.py
import asyncio
import os
import re
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect, TimeoutError as PlaywrightTimeoutError

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

async def send_msg(context, chat_id, text):
    try:
        await context.bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        pass

async def handle_error(page, context, chat_id, step_name, error_msg):
    safe_error = str(error_msg)[:300]
    shot_path = f"/tmp/err_{step_name}_{chat_id}.png"
    try:
        await page.screenshot(path=shot_path, full_page=True)
        await context.bot.send_message(chat_id=chat_id, text=f"❌ توقف التنفيذ في مرحلة: {step_name}\nالسبب: {safe_error}")
        with open(shot_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
        if os.path.exists(shot_path): os.remove(shot_path)
    except Exception:
        await context.bot.send_message(chat_id=chat_id, text=f"⚠️ توقف في {step_name} (تعذر أخذ صورة).")

async def handle_tos(page):
    """دالة احترافية للتعامل مع شروط الخدمة: تنتظرها، تضغط المربعات، وتنتظر اختفاءها"""
    try:
        # ننتظر حتى 8 ثوانٍ لظهور زر الموافقة
        agree_btn = page.get_by_role("button", name="Agree and continue")
        await agree_btn.wait_for(state="visible", timeout=8000)
        
        log.info("⏳ تم اكتشاف نافذة الشروط، جاري الموافقة...")
        
        # الضغط على جميع مربعات الاختيار الموجودة
        checkboxes = page.get_by_role("checkbox")
        count = await checkboxes.count()
        for i in range(count):
            if not await checkboxes.nth(i).is_checked():
                await checkboxes.nth(i).click(force=True)
                await page.wait_for_timeout(500)
        
        # التأكد من أن الزر أصبح قابلاً للنقر ثم الضغط عليه
        if await agree_btn.is_enabled():
            await agree_btn.click(force=True)
            
        # ننتظر حتى تختفي النافذة تماماً
        await agree_btn.wait_for(state="hidden", timeout=10000)
        await page.wait_for_timeout(1000)
        log.info("✅ تمت الموافقة على الشروط")
    except Exception:
        # إذا لم تظهر النافذة، نكمل عادي
        pass

def extract_project_id(url):
    match = re.search(r'(qwiklabs-gcp-[\w-]+)', url)
    return match.group(1) if match else None

def extract_domain_from_service_url(service_url: str) -> str:
    s = (service_url or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()

async def run_sso_flow(update, context, sso_url, image):
    chat_id = update.effective_chat.id
    project_id = extract_project_id(sso_url)
    if not project_id:
        await send_msg(context, chat_id, "❌ Project ID غير موجود في الرابط.")
        return

    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None

    try:
        ctx = await browser.start()
        page = await ctx.new_page()
        
        # 1) فتح الرابط
        await send_msg(context, chat_id, "🔄 جاري فتح الرابط...")
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)
        
        # الانتظار الذكي للدخول
        try:
            # ننتظر حتى يتم التحويل لصفحة الداشبورد
            await page.wait_for_url(re.compile(r".*(/home/dashboard|/dashboard).*"), timeout=45000)
        except PlaywrightTimeoutError:
            body_text = await page.locator("body").inner_text()
            if "Account deleted" in body_text or "تم حذف الحساب" in body_text:
                raise Exception("الحساب محذوف أو تم إغلاقه.")
            raise Exception("انتهت مهلة الدخول. التوكن غير صالح.")
            
        current_qs = parse_qs(urlparse(page.url).query)
        authuser = current_qs.get('authuser', ['1'])[0]
        
        # 2) تفعيل API
        await send_msg(context, chat_id, "🔄 الخطوة 1: تفعيل Cloud Run API...")
        api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
        await page.goto(api_url, wait_until="domcontentloaded")
        
        # 🔥 التعامل مع الشروط إن ظهرت
        await handle_tos(page)
        
        enable_btn = page.get_by_role("button", name="Enable")
        manage_btn = page.get_by_role("button", name="Manage")
        
        try:
            await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=15000)
            if await enable_btn.is_visible():
                await enable_btn.click(force=True)
                # ننتظر حتى يتم التفعيل
                await expect(manage_btn.or_(page.get_by_text("Disable API"))).to_be_visible(timeout=60000)
            await send_msg(context, chat_id, "✅ تم تفعيل API بنجاح.")
        except Exception:
            await send_msg(context, chat_id, "⚠️ API مفعل مسبقاً، جاري المتابعة...")
            
        # 3) إنشاء الخدمة
        await send_msg(context, chat_id, "🔄 الخطوة 2: إنشاء خدمة Cloud Run...")
        run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
        await page.goto(run_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        
        # 🔥 التأكد من الشروط مرة أخرى
        await handle_tos(page)
        
        try:
            label = page.get_by_text("Container Image URL").first
            await label.click(force=True)
            await page.wait_for_timeout(500)
            await page.keyboard.type(image, delay=50)
        except Exception as e:
            raise Exception(f"فشل في إدخال رابط الصورة: {str(e)}")
        
        await page.wait_for_timeout(2000)
        
        try:
            # 🔥 التأكد من الشروط قبل الإنشاء
            await handle_tos(page)
            
            await page.get_by_role("radio", name="Allow public access").click(force=True)
            await page.get_by_role("radio", name="Instance-based").click(force=True)
            try:
                await page.get_by_role("button", name="Hide").click(force=True, timeout=2000)
            except: pass
            
            await page.keyboard.press("End")
            await page.wait_for_timeout(1000)
            await page.get_by_role("button", name="Create").click(force=True)
            await send_msg(context, chat_id, "✅ تم إرسال طلب الإنشاء.")
        except Exception as e:
            raise Exception(f"فشل في إعدادات الإنشاء: {str(e)}")

        # 4) انتظار النشر
        await send_msg(context, chat_id, "⏳ الخطوة 3: انتظار رابط النشر (قد يستغرق دقيقة)...")
        link_locator = page.locator('a[href*="run.app"]')
        await link_locator.wait_for(state="visible", timeout=120000) 
        final_url = await link_locator.get_attribute("href")
        domain = extract_domain_from_service_url(final_url)
        
        # 5) الرسالة النهائية
        vless_result = VLESS_TEMPLATE.format(domain=domain)
        success_msg = (
            f"🎉 **تم النشر بنجاح!**\n\n"
            f"🔗 **الرابط:**\n`{final_url}`\n\n"
            f"📋 **رابط VLESS:**\n`{vless_result}`"
        )
        await context.bot.send_message(chat_id=chat_id, text=success_msg, parse_mode="Markdown")
        
    except Exception as e:
        if page:
            await handle_error(page, context, chat_id, "خطأ في التنفيذ", str(e))
        else:
            await send_msg(context, chat_id, f"❌ خطأ: {str(e)[:300]}")
    finally:
        await browser.close()
