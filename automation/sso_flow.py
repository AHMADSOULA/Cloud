# automation/sso_flow.py
import asyncio
import os
import re
import time
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect, TimeoutError as PlaywrightTimeoutError

log = get_logger("SSOFlow")

VLESS_TEMPLATE = (
    "vless://aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000@google.com:443"
    "?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

async def update_msg(msg, text):
    try: await msg.edit_text(text, parse_mode="Markdown")
    except Exception: pass

async def send_error_screenshot(page, context, chat_id, error_msg, step_name):
    """ترسل صورة للشاشة مع سبب الخطأ الدقيق"""
    try:
        await asyncio.sleep(1) # انتظار بسيط لتحديث الشاشة
        img_bytes = await page.screenshot(full_page=True, timeout=5000)
        caption = f"❌ **توقف التنفيذ في مرحلة: {step_name}**\n\n🔍 **سبب الخطأ:**\n`{str(error_msg)[:800]}`"
        await context.bot.send_photo(chat_id=chat_id, photo=img_bytes, caption=caption, parse_mode="Markdown")
    except Exception as e:
        log.error(f"Failed to take screenshot: {e}")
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
    """التعامل القوي مع نافذة الشروط (TOS)"""
    dialog_selector = "div.mat-mdc-dialog-content"
    try:
        if await page.locator(dialog_selector).is_visible(timeout=3000):
            log.info("⏳ تم اكتشاف نافذة الشروط. جاري المعالجة...")
            try:
                await page.evaluate(f"""
                    const d = document.querySelector('{dialog_selector}');
                    if (d) d.scrollTop = d.scrollHeight;
                """)
                await asyncio.sleep(0.5)
            except: pass
            await page.evaluate("""
                () => {
                    const cb = document.querySelector('mat-checkbox');
                    if (cb && cb.getAttribute('aria-checked') !== 'true') {
                        cb.click();
                    }
                }
            """)
            await asyncio.sleep(1.5)
            await page.evaluate("""
                () => {
                    const btns = Array.from(document.querySelectorAll('button'));
                    const agree = btns.find(b => b.innerText.includes('Agree and continue'));
                    if (agree) {
                        agree.disabled = false;
                        agree.click();
                    }
                }
            """)
            log.info("⏳ في انتظار اختفاء نافذة الشروط...")
            await page.wait_for_selector(dialog_selector, state="hidden", timeout=15000)
            await asyncio.sleep(1)
            log.info("✅ تمت الموافقة واختفاء النافذة.")
    except Exception as e:
        log.warning(f"⚠️ لم يتم العثور على نافذة الشروط أو حدث خطأ: {e}")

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
                raise Exception("انتهت مهلة الدخول.")
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تسجيل الدخول")
            return False, None, None, 0

        await step2_tos_and_country(page)
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]

        # --- المرحلة 2: تفعيل API ---
        api_success = False
        try:
            await update_msg(status_msg, "🛠️ **جاري تفعيل Cloud Run API...**")
            api_url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={project_id}&authuser={authuser}"
            await page.goto(api_url, wait_until="domcontentloaded")
            
            for attempt in range(3): # 3 محاولات
                await step2_tos_and_country(page) # إغلاق أي شروط
                
                enable_btn = page.get_by_role("button", name="Enable")
                manage_btn = page.get_by_role("button", name="Manage")
                disable_api_text = page.get_by_text("Disable API")

                # إذا كان مفعلاً بالفعل
                if await manage_btn.is_visible(timeout=2000) or await disable_api_text.is_visible(timeout=1000):
                    api_success = True
                    break

                if await enable_btn.is_visible(timeout=5000):
                    await enable_btn.click(force=True)
                    await page.wait_for_timeout(2000)
                    
                    # التحقق من وجود خطأ
                    error_dialog = page.locator("text='Error enabling API'")
                    if await error_dialog.is_visible(timeout=3000):
                        log.warning("⚠️ ظهر خطأ تفعيل API، جاري إغلاقه...")
                        await page.evaluate("""
                            () => {
                                const closeBtn = document.querySelector('button[aria-label="Close"]');
                                if (closeBtn) closeBtn.click();
                            }
                        """)
                        await page.wait_for_timeout(1000)
                        await step2_tos_and_country(page)
                        continue # إعادة المحاولة
                    
                    # الانتظار حتى يتحول الزر إلى Manage
                    try:
                        await expect(manage_btn.or_(disable_api_text)).to_be_visible(timeout=15000)
                        api_success = True
                        break
                    except:
                        pass # فشلت المحاولة، سنعيد المحاولة في الدورة القادمة
                
                await page.wait_for_timeout(2000)
                
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "تفعيل API")
            return False, None, None, 0

        if not api_success:
            # 🔥 هنا نأخذ صورة للشاشة لأننا فشلنا في التفعيل
            await send_error_screenshot(page, context, chat_id, "فشل تفعيل API بعد 3 محاولات. يرجى التحقق من الصورة.", "تفعيل API")
            return False, None, None, 0

        # --- المرحلة 3: إنشاء الخدمة ---
        try:
            await update_msg(status_msg, "🚀 **جاري إنشاء الخدمة وتعبئة البيانات...**")
            run_url = f"https://console.cloud.google.com/run/create?project={project_id}&authuser={authuser}"
            await page.goto(run_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)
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
                await page.wait_for_timeout(500)
                await page.keyboard.type(image, delay=20)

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

        # --- المرحلة 4: انتظار الرابط ---
        try:
            await update_msg(status_msg, "⏳ **تم الإرسال، جاري انتظار رابط النشر (قد يستغرق دقيقة)...**")
            link_locator = page.locator('a[href*="run.app"]')
            await link_locator.wait_for(state="visible", timeout=180000)
            final_url = await link_locator.get_attribute("href")
            domain = final_url.replace("https://", "").split("/")[0]
        except Exception as e:
            await send_error_screenshot(page, context, chat_id, e, "انتظار رابط النشر")
            return False, None, None, 0

        duration_sec = int(time.time() - start_time)
        duration_str = f"{duration_sec // 60} دقيقة و {duration_sec % 60} ثانية" if duration_sec >= 60 else f"{duration_sec} ثانية"
        return True, final_url, domain, duration_str

    except Exception as e:
        if page:
            await send_error_screenshot(page, context, chat_id, e, "خطأ غير متوقع")
        return False, None, None, 0
    finally:
        await browser.close()
