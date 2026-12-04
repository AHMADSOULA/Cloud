# automation/sso_flow.py
import asyncio
import os
import re
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

async def send_step_shot(page, context, chat_id, text):
    """دالة تأخذ صورة وترسلها مع الرسالة"""
    try:
        await page.wait_for_timeout(1000) 
        img_bytes = await page.screenshot(full_page=False, timeout=5000)
        await context.bot.send_photo(chat_id=chat_id, photo=img_bytes, caption=text, parse_mode="Markdown")
    except Exception:
        await context.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")

async def step1_welcome_screen(page):
    """التعامل مع صفحة الترحيب (I understand)"""
    try:
        await page.wait_for_load_state("networkidle", timeout=10000)
    except: pass
    
    await page.wait_for_timeout(2000)    
    await page.keyboard.press("Enter")
    
    # النزول لأسفل الصفحة
    await page.keyboard.press("End")
    await page.wait_for_timeout(1000)
    
    try:
        button = page.locator("text='I understand'")
        if await button.is_visible(timeout=3000):
            await button.click(force=True)
    except: pass
    
    try:
        await page.wait_for_load_state("networkidle", timeout=10000)
    except: pass

async def step2_tos_and_country(page):
    """التعامل الدقيق مع نافذة الشروط (TOS) لضمان النقر الصحيح"""
    try:
        # البحث عن النافذة المنبثقة (Modal)
        dialog = page.locator("mat-dialog-container")
        
        # إذا كانت النافذة موجودة ومرئية
        if await dialog.is_visible(timeout=3000):
            log.info("⚠️ تم اكتشاف نافذة الشروط (TOS)، جاري النزول والموافقة...")
            
            # 1. النزول لأسفل
            await page.keyboard.press("End")
            await page.wait_for_timeout(1000)
            
            # 2. تحديد مربع الاختيار (استهداف mat-checkbox أو input)
            try:
                # محاولة النقر على عنصر mat-checkbox (تصميم جوجل)
                checkbox = dialog.locator("mat-checkbox").first
                if await checkbox.count() > 0:
                    await checkbox.click(force=True)
                else:
                    # محاولة احتياطية
                    await dialog.locator("input[type='checkbox']").first.click(force=True)
            except Exception as e:
                log.warning(f"فشل النقر على المربع: {e}")
                
            await page.wait_for_timeout(1000)
            
            # 3. النقر على زر الموافقة (مع الانتظار حتى يصبح مفعلاً)
            agree_btn = dialog.get_by_role("button", name="Agree and continue")
            if await agree_btn.is_visible():
                # ننتظر حتى يتفعل الزر بعد تحديد المربع
                for _ in range(10):
                    if await agree_btn.is_enabled():
                        await agree_btn.click(force=True)
                        break
                    await page.wait_for_timeout(500)
            
            # 4. انتظار اختفاء النافذة تماماً
            await dialog.wait_for(state="hidden", timeout=10000)
            await page.wait_for_timeout(1000)
            log.info("✅ تمت الموافقة على الشروط بنجاح.")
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
        await context.bot.send_message(chat_id=chat_id, text="❌ Project ID غير موجود في الرابط.")
        return

    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None

    try:
        ctx = await browser.start()
        page = await ctx.new_page()
        
        # 1) فتح الرابط
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)
        await send_step_shot(page, context, chat_id, "🚀 **الخطوة 1:** تم فتح الرابط، جاري تجاوز صفحة الترحيب...")
        
        await step1_welcome_screen(page)
        
        # ⏳ الانتظار الذكي: ننتظر حتى يتم التحويل لـ Google Cloud
        logged_in = False
        for i in range(25): 
            await asyncio.sleep(1)
            
            if "console.cloud.google.com" in page.url.lower():
                logged_in = True
                break
                
            body_text = ""
            try: body_text = await page.locator("body").inner_text()
            except: pass

            if "Email or phone" in body_text or "Account deleted" in body_text:
                await send_step_shot(page, context, chat_id, "❌ **توقف التنفيذ:** الحساب محذوف أو الرابط غير صالح (يطلب تسجيل دخول).")
                return
            
            # تجاوز أي شروط قد تظهر أثناء الانتظار
            await step2_tos_and_country(page)

        if not logged_in:
            await send_step_shot(page, context, chat_id, "❌ **توقف التنفيذ:** انتهت المهلة، لم يتم التحويل إلى Google Cloud.")
            return

        # نجح الدخول
        await send_step_shot(page, context, chat_id, "✅ **الخطوة 2:** تم الدخول للوحة التحكم بنجاح.")
        
        # 🔥 تجاوز الشروط فوراً بعد الدخول (لحل مشكلة الصورة)
        await step2_tos_and_country(page)
        
        current_qs = parse_qs(urlparse(page.url).query)
        authuser = current_qs.get('authuser', ['1'])[0]
        
        # 2) تفعيل API
        api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
        await page.goto(api_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        
        # 🔥 تجاوز الشروط في صفحة الـ API (هذا ما يسبب المشكلة في صورتك)
        await step2_tos_and_country(page)
        
        enable_btn = page.get_by_role("button", name="Enable")
        manage_btn = page.get_by_role("button", name="Manage")
        
        try:
            await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=15000)
            if await enable_btn.is_visible():
                await enable_btn.click(force=True)
                await send_step_shot(page, context, chat_id, "⏳ **الخطوة 3:** جاري تفعيل API...")
                await expect(manage_btn.or_(page.get_by_text("Disable API"))).to_be_visible(timeout=40000)
            await send_step_shot(page, context, chat_id, "✅ **الخطوة 4:** تم تفعيل API.")
        except Exception:
            await send_step_shot(page, context, chat_id, "⚠️ **الخطوة 4:** API مفعل مسبقاً، متابعة...")
            
        # 3) إنشاء الخدمة
        run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
        await page.goto(run_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        
        # 🔥 تجاوز الشروط قبل تعبئة البيانات
        await step2_tos_and_country(page)
        
        await send_step_shot(page, context, chat_id, "🚀 **الخطوة 5:** جاري تعبئة البيانات...")
        try:
            label = page.get_by_text("Container Image URL").first
            await label.click(force=True)
            await page.wait_for_timeout(500)
            await page.keyboard.type(image, delay=20)
        except Exception as e:
            await send_step_shot(page, context, chat_id, f"❌ **خطأ في التعبئة:** {str(e)[:100]}")
            return
        
        await page.wait_for_timeout(1500)
        
        try:
            # 🔥 تجاوز الشروط قبل الإرسال
            await step2_tos_and_country(page)
            
            await page.get_by_role("radio", name="Allow public access").click(force=True)
            await page.get_by_role("radio", name="Instance-based").click(force=True)
            try: await page.get_by_role("button", name="Hide").click(force=True, timeout=2000)
            except: pass
            
            await page.keyboard.press("End")
            await page.wait_for_timeout(500)
            await page.get_by_role("button", name="Create").click(force=True)
            
            await send_step_shot(page, context, chat_id, "✅ **الخطوة 6:** تم الإرسال، جاري انتظار النشر...")
        except Exception as e:
            await send_step_shot(page, context, chat_id, f"❌ **خطأ في الإنشاء:** {str(e)[:100]}")
            return

        # 4) انتظار النشر
        link_locator = page.locator('a[href*="run.app"]')
        await link_locator.wait_for(state="visible", timeout=90000) 
        final_url = await link_locator.get_attribute("href")
        domain = extract_domain_from_service_url(final_url)
        
        # 5) الرسالة النهائية
        vless_result = VLESS_TEMPLATE.format(domain=domain)
        success_msg = (
            f"🎉 **تم النشر بنجاح!**\n\n"
            f"🔗 **الرابط:**\n`{final_url}`\n\n"
            f"📋 **رابط VLESS:**\n`{vless_result}`"
        )
        await send_step_shot(page, context, chat_id, success_msg)
        
    except Exception as e:
        if page:
            await send_step_shot(page, context, chat_id, f"❌ **خطأ غير متوقع:** {str(e)[:200]}")
        else:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ **خطأ:** {str(e)[:200]}")
    finally:
        await browser.close()
