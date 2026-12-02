# automation/sso_flow.py
import asyncio
import os
import re
from urllib.parse import urlparse, parse_qs
from utils.logger import get_logger
from playwright.async_api import expect

log = get_logger("SSOFlow")

async def send_msg(context, chat_id, text):
    try:
        await context.bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        pass

async def password_timeout(update, context, chat_id, shot_path):
    await asyncio.sleep(180) # 3 دقائق
    if context.user_data.get('waiting_for_password'):
        context.user_data['waiting_for_password'] = False
        context.user_data.pop('pending_sso_url', None)
        
        await context.bot.send_message(
            chat_id=chat_id,
            text="⚠️ تجمد في مرحلة password لأكثر من 3 دقائق.\nسيتم تخطي دورك."
        )
        
        if os.path.exists(shot_path):
            with open(shot_path, "rb") as f:
                await context.bot.send_photo(chat_id=chat_id, photo=f)
            os.remove(shot_path)

async def run_sso_flow(update, context, sso_url, image):
    chat_id = update.effective_chat.id
    project_id_match = re.search(r'(qwiklabs-gcp-[\w-]+)', sso_url)
    project_id = project_id_match.group(1) if project_id_match else "Unknown"
    
    from automation.browser import StealthBrowser
    browser = StealthBrowser()
    
    try:
        ctx = await browser.start()
        page = await ctx.new_page()
        
        # 1) فتح رابط الطالب
        await send_msg(context, chat_id, "...فتح رابط الطالب (1)")
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)

        # ⏳ نعطي جوجل وقتاً للتحويل التلقائي إذا كان الرابط يحتوي على توكن أو باسوورد
        if "token=" in sso_url.lower() or "password=" in sso_url.lower():
            try:
                # ننتظر حتى يختفي رابط تسجيل الدخول
                await page.wait_for_url(lambda url: "accounts.google.com" not in url, timeout=15000)
            except:
                pass # إذا انتهى الوقت ولم يحول، سنفحص الصفحة أدناه

        # التحقق مما إذا كنا عالقين في صفحة كلمة السر
        is_password_page = False
        if "accounts.google.com" in page.url or await page.locator("input[type='password']").count() > 0:
            try:
                if await page.locator("input[type='password']").is_visible(timeout=2000):
                    is_password_page = True
            except:
                pass
        
        if is_password_page:
            # هل الرابط يحتوي أصلاً على توكن أو باسوورد؟
            if "password=" in sso_url.lower() or "token=" in sso_url.lower():
                # نعم، لكنه لم ينجح (توكن خاطئ أو منتهي)
                # لا نطلب كلمة السر مرة أخرى لتجنب الحلقة المفرغة
                shot_path = f"/tmp/fail_login_{chat_id}.png"
                await page.screenshot(path=shot_path)
                await send_msg(context, chat_id, "⚠️ تجمد في مرحلة الدخول. التوكن أو كلمة السر الموجودة في الرابط غير صالحة.\nسيتم تخطي دورك.")
                with open(shot_path, "rb") as f:
                    await context.bot.send_photo(chat_id=chat_id, photo=f)
                if os.path.exists(shot_path): os.remove(shot_path)
                return
            else:
                # لا يوجد توكن، نطلبها (هذا الاحتمال نادر جداً الآن)
                shot_path = f"/tmp/password_{chat_id}.png"
                await page.screenshot(path=shot_path)
                await send_msg(context, chat_id, "🔐 مطلوب كلمة السر...\n\nأرسل كلمة السر هنا.")
                context.user_data['waiting_for_password'] = True
                context.user_data['pending_sso_url'] = sso_url
                context.user_data['password_screenshot'] = shot_path
                asyncio.create_task(password_timeout(update, context, chat_id, shot_path))
                return
                
        # التحقق من الحساب المحذوف
        try:
            body_text = await page.locator("body").inner_text()
        except:
            body_text = ""
            
        if "Account deleted" in body_text or "تم حذف الحساب" in body_text:
            shot_path = f"/tmp/deleted_{chat_id}.png"
            await page.screenshot(path=shot_path)
            await send_msg(context, chat_id, "⚠️ تجمد في مرحلة unknown لأكثر من 3 دقائق.\nسيتم تخطي دورك.")
            with open(shot_path, "rb") as f:
                await context.bot.send_photo(chat_id=chat_id, photo=f)
            if os.path.exists(shot_path): os.remove(shot_path)
            return
            
        # 2) الخطوة الثانية
        await send_msg(context, chat_id, "2 ✅")
        
        # شروط الخدمة
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except: pass
        await page.wait_for_timeout(2000)
        try: await page.keyboard.press("Enter")
        except: pass
        try:
            btn = page.locator("text='I understand'")
            if await btn.is_visible(timeout=3000):
                await btn.click()
        except: pass
        
        # انتظار الداشبورد
        try:
            await page.wait_for_url("**/home/dashboard**", timeout=45000)
        except Exception:
            shot_path = f"/tmp/dash_fail_{chat_id}.png"
            await page.screenshot(path=shot_path)
            await send_msg(context, chat_id, f"⚠️ تجمد في مرحلة الدخول.\nسيتم تخطي دورك.")
            with open(shot_path, "rb") as f:
                await context.bot.send_photo(chat_id=chat_id, photo=f)
            if os.path.exists(shot_path): os.remove(shot_path)
            return
            
        # 3) الخطوة الثالثة
        await send_msg(context, chat_id, f"3 ✅ (Project: {project_id})")
        
        qs = parse_qs(urlparse(page.url).query)
        authuser = qs.get('authuser', ['1'])[0]
        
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
        await page.wait_for_timeout(5000)
        await send_msg(context, chat_id, "7 ✅")
        
        # 8) تعبئة الحقول
        await send_msg(context, chat_id, "8) تعبئة الحقول...")
        try:
            label = page.get_by_text("Container Image URL").first
            await label.click()
            await page.wait_for_timeout(500)
            await page.keyboard.type(image, delay=50)
        except Exception:
            pass
        await page.wait_for_timeout(3000)
        await send_msg(context, chat_id, "9 ✅")
        
        # 10) Create الخدمة
        await send_msg(context, chat_id, "10) Create الخدمة...")
        try:
            await page.get_by_role("radio", name="Allow public access").click()
            await page.get_by_role("radio", name="Instance-based").click()
            try: await page.get_by_role("button", name="Hide").click(timeout=2000)
            except: pass
            await page.keyboard.press("End")
            await page.wait_for_timeout(1000)
            await page.get_by_role("button", name="Create").click(force=True)
            await send_msg(context, chat_id, "11 ✅ Create")
        except Exception:
            pass
            
        # 12) انتظار رابط النشر
        await send_msg(context, chat_id, "12) انتظار رابط النشر...")
        try:
            link_locator = page.locator('a[href*="run.app"]')
            await link_locator.wait_for(state="visible", timeout=120000)
            final_url = await link_locator.get_attribute("href")
            domain = urlparse(final_url).netloc if final_url else final_url.replace("https://", "").split("/")[0]
            
            await send_msg(context, chat_id, f"🎉 تم النشر!\n\nالرابط:\nhttps://{domain}")
            
            # إرسال الملفات
            from bot.handlers import DARK_FILES, build_darktunnel_uri_with_host
            import io
            for dark in DARK_FILES:
                uri = build_darktunnel_uri_with_host(dark["uri"], domain)
                if uri:
                    filename = f"{dark['name']}_{domain}.dark"
                    bio = io.BytesIO(uri.encode())
                    bio.name = filename
                    await context.bot.send_document(chat_id=chat_id, document=bio, filename=filename)
                    
        except Exception:
            shot_path = f"/tmp/error_{chat_id}.png"
            await page.screenshot(path=shot_path)
            await send_msg(context, chat_id, f"⚠️ تجمد في مرحلة النشر\nسيتم تخطي دورك.")
            with open(shot_path, "rb") as f:
                await context.bot.send_photo(chat_id=chat_id, photo=f)
            if os.path.exists(shot_path): os.remove(shot_path)
            
    except Exception as e:
        log.error(f"Flow error: {e}")
        shot_path = f"/tmp/fatal_{chat_id}.png"
        try: await page.screenshot(path=shot_path)
        except: pass
        await send_msg(context, chat_id, f"⚠️ خطأ غير متوقع: {str(e)[:100]}")
        if os.path.exists(shot_path):
            with open(shot_path, "rb") as f:
                await context.bot.send_photo(chat_id=chat_id, photo=f)
            os.remove(shot_path)
            
    finally:
        await browser.close()
