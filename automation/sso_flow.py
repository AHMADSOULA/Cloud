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

async def send_msg(context, chat_id, text):
    try:
        await context.bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        pass

async def handle_step_error(page, context, chat_id, step_name, error_msg):
    safe_error = str(error_msg)[:300]
    shot_path = f"/tmp/err_{step_name}_{chat_id}.png"
    try:
        await page.screenshot(path=shot_path, full_page=True)
        await context.bot.send_message(chat_id=chat_id, text=f"⚠️ توقف التنفيذ في مرحلة: {step_name}\nالسبب: {safe_error}")
        with open(shot_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
        if os.path.exists(shot_path): os.remove(shot_path)
    except Exception:
        await context.bot.send_message(chat_id=chat_id, text=f"⚠️ توقف في {step_name} (تعذر أخذ صورة).")

async def handle_tos(page):
    """اكتشاف وإغلاق نافذة شروط الخدمة إذا كانت موجودة"""
    # 1. التحقق من وجود زر الموافقة
    agree_btn = page.get_by_role("button", name="Agree and continue")
    try:
        if await agree_btn.is_visible(timeout=3000):
            log.info("⏳ تم اكتشاف نافذة الشروط، جاري الموافقة...")
            # تحديد مربعات الاختيار
            checkboxes = page.get_by_role("checkbox")
            if await checkboxes.count() >= 2:
                await checkboxes.nth(0).click()
                await asyncio.sleep(1)
                await checkboxes.nth(1).click()
            await agree_btn.click()
            await page.wait_for_load_state("domcontentloaded")
            await page.wait_for_timeout(1000)
            log.info("✅ تمت الموافقة على الشروط")
            return True
    except Exception:
        pass
    
    # 2. إذا لم يظهر الزر، قد تكون النافذة موجودة لكن الزر ليس ظاهراً
    # نحاول إزالة أي عناصر حاجبة (modal overlay) عبر JavaScript
    try:
        await page.evaluate("""
            () => {
                // إزالة أي نوافذ منبثقة من نوع mat-dialog
                document.querySelectorAll('mat-dialog-container, .cdk-overlay-backdrop, .cdk-overlay-container').forEach(el => {
                    if (el.style.display !== 'none') {
                        el.style.display = 'none';
                    }
                });
            }
        """)
        await page.wait_for_timeout(500)
    except Exception:
        pass
    
    return False

async def run_sso_flow(update, context, sso_url, image):
    chat_id = update.effective_chat.id
    project_id_match = re.search(r'(qwiklabs-gcp-[\w-]+)', sso_url)
    project_id = project_id_match.group(1) if project_id_match else "Unknown"
    
    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    page = None
    
    try:
        ctx = await browser.start()
        page = await ctx.new_page()
        
        # 1) فتح الرابط
        await send_msg(context, chat_id, "...فتح رابط الطالب (1)")
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)

        # ⏳ نظام الانتظار الذكي (كما هو)
        logged_in = False
        for _ in range(30):
            await asyncio.sleep(1)
            if "console.cloud.google.com" in page.url:
                logged_in = True
                break
            try:
                body_text = await page.locator("body").inner_text()
                if "Account deleted" in body_text or "تم حذف الحساب" in body_text:
                    await handle_step_error(page, context, chat_id, "unknown", "الحساب محذوف.")
                    return
            except: pass
            if "accounts.google.com" in page.url:
                try:
                    if await page.locator("input[type='password']").is_visible():
                        if "password=" in sso_url.lower() or "token=" in sso_url.lower():
                            await handle_step_error(page, context, chat_id, "الدخول", "التوكن أو كلمة السر غير صالحة.")
                            return
                        else:
                            shot_path = f"/tmp/password_{chat_id}.png"
                            await page.screenshot(path=shot_path)
                            await send_msg(context, chat_id, "🔐 مطلوب كلمة السر...\n\nأرسل كلمة السر هنا.")
                            context.user_data['waiting_for_password'] = True
                            context.user_data['pending_sso_url'] = sso_url
                            context.user_data['password_screenshot'] = shot_path
                            return
                except: pass

        if not logged_in:
            await handle_step_error(page, context, chat_id, "الدخول", "انتهت مهلة الانتظار ولم يتم التحويل للداشبورد.")
            return

        await send_msg(context, chat_id, "2 ✅")
        
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]
        await send_msg(context, chat_id, f"3 ✅ (Project: {project_id})")
        
        # 4) تفعيل Cloud Run API
        await send_msg(context, chat_id, "4) تفعيل Cloud Run API...")
        try:
            api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
            await page.goto(api_url, wait_until="domcontentloaded")
            enable_btn = page.get_by_role("button", name="Enable")
            manage_btn = page.get_by_role("button", name="Manage")
            await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=15000)
            if await enable_btn.is_visible():
                await enable_btn.click()
                await expect(manage_btn.or_(page.get_by_text("Disable API"))).to_be_visible(timeout=60000)
            await send_msg(context, chat_id, "5 ✅ API مفعل")
        except Exception:
            await send_msg(context, chat_id, "5 ⚠️ API مؤكد، متابعة...")
            
        # 6) فتح Cloud Run
        await send_msg(context, chat_id, "6) فتح Cloud Run...")
        run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
        await page.goto(run_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000) # انتظار قصير
        
        # 🔥 إغلاق نافذة الشروط إذا ظهرت (هذا هو الإصلاح الرئيسي)
        await handle_tos(page)
        
        await send_msg(context, chat_id, "7 ✅")
        
        # 8) تعبئة الحقول
        await send_msg(context, chat_id, "8) تعبئة الحقول...")
        try:
            # 🔥 البحث عن حقل الإدخال مباشرة بدلاً من label
            input_field = page.locator('input[placeholder*="Container Image"], input[type="text"]').first
            await input_field.wait_for(state="visible", timeout=10000)
            await input_field.click()
            await page.wait_for_timeout(500)
            await page.keyboard.type(image, delay=50)
            await page.wait_for_timeout(1000)
        except Exception as e:
            # محاولة احتياطية: استخدام force=True
            try:
                input_field = page.locator('input[type="text"]').first
                await input_field.click(force=True, timeout=5000)
                await page.keyboard.type(image, delay=50)
            except Exception as e2:
                await handle_step_error(page, context, chat_id, "تعبئة الحقول", e2)
                return
            
        await page.wait_for_timeout(2000)
        await send_msg(context, chat_id, "9 ✅")
        
        # 10) Create الخدمة
        await send_msg(context, chat_id, "10) Create الخدمة...")
        try:
            # 🔥 إغلاق أي نافذة شروط متبقية قبل الإنشاء
            await handle_tos(page)
            
            await page.get_by_role("radio", name="Allow public access").click()
            await page.get_by_role("radio", name="Instance-based").click()
            try: await page.get_by_role("button", name="Hide").click(timeout=2000)
            except: pass
            await page.keyboard.press("End")
            await page.wait_for_timeout(1000)
            await page.get_by_role("button", name="Create").click(force=True)
            await send_msg(context, chat_id, "11 ✅ Create")
        except Exception as e:
            await handle_step_error(page, context, chat_id, "Create الخدمة", e)
            return
            
        # 12) انتظار رابط النشر
        await send_msg(context, chat_id, "12) انتظار رابط النشر...")
        try:
            link_locator = page.locator('a[href*="run.app"]')
            await link_locator.wait_for(state="visible", timeout=120000)
            final_url = await link_locator.get_attribute("href")
            domain = urlparse(final_url).netloc if final_url else final_url.replace("https://", "").split("/")[0]
            
            vless_link = VLESS_TEMPLATE.format(domain=domain)
            success_msg = (
                f"🎉 تم النشر!\n\n"
                f"الرابط:\n{final_url}\n\n"
                f"📋 VLESS:\n`{vless_link}`"
            )
            await send_msg(context, chat_id, success_msg)
                    
        except Exception as e:
            await handle_step_error(page, context, chat_id, "انتظار رابط النشر", e)
            return
            
    except Exception as e:
        if page:
            await handle_step_error(page, context, chat_id, "خطأ غير متوقع", e)
        else:
            await send_msg(context, chat_id, f"⚠️ خطأ غير متوقع: {str(e)[:100]}")
    finally:
        await browser.close()
