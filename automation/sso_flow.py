"""
automation/sso_flow.py
"""
import re
import io
import asyncio
from urllib.parse import urlparse, parse_qs
from telegram import InputFile

from automation.console import CloudConsole
from utils.logger import get_logger

log = get_logger("SSOFlow")

def extract_project_id(url: str) -> str:
    m = re.search(r'(qwiklabs-gcp-[\w-]+)', url or "")
    return m.group(1) if m else None

def extract_domain_from_service_url(service_url: str) -> str:
    s = (service_url or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()

async def run_sso_flow(context, sso_url: str, image: str, bot, chat_id: int, user_data: dict, user_tag="@user") -> dict:
    project_id = extract_project_id(sso_url)
    if not project_id:
        raise RuntimeError("❌ Project ID ماكانش في الرابط.")

    log.info(f"🚀 SSO flow — project={project_id}")
    console = CloudConsole(context, user_tag=user_tag)

    await bot.send_message(chat_id, "☁️ **GC.Run**\n✅ تم استلام الرابط. جاري التنفيذ الآن...")
    await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 1) فتح رابط الطالب...")

    page = await context.new_page()
    try:
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(2)

        # 🔐 فحص كلمة السر
        if await console.check_for_password(page):
            screenshot_bytes = await page.screenshot(full_page=True)
            await bot.send_photo(
                chat_id=chat_id, 
                photo=InputFile(io.BytesIO(screenshot_bytes), filename="pass.png"),
                caption="🔐 **مطلوب كلمة السر**\n\nأرسل كلمة السر هنا."
            )
            
            user_data['waiting_for_pass'] = True
            user_data['pass_event'] = asyncio.Event()
            
            try:
                # الانتظار 3 دقائق (180 ثانية)
                await asyncio.wait_for(user_data['pass_event'].wait(), timeout=180)
                pwd = user_data.get('pass_value')
                
                pwd_input = page.locator('input[type="password"]')
                await pwd_input.fill(pwd)
                await page.keyboard.press("Enter")
                await page.wait_for_load_state("networkidle")
                
            except asyncio.TimeoutError:
                await bot.send_message(chat_id, "⚠️ **تجمد في مرحلة password لأكثر من 3 دقائق سيتم تخطي دورك.**")
                return {"error": "Timeout password"}

        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 2) ✅")
        await console.step1_welcome_screen(page)
        
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 3) ✅ (Project: {project_id})")
        try:
            await page.wait_for_url("**/home/dashboard**", timeout=45000)
        except: 
            pass

        authuser = parse_qs(urlparse(page.url).query).get('authuser', ['1'])[0]
        
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 4) تفعيل Cloud Run API...")
        await console.step2_tos_and_country(page)
        await console.step3_enable_api(page, project_id, authuser)
        
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 5) ⚠️ API مؤكد، متابعة...")
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 6) فتح Cloud Run...")
        
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 7) ✅")
        await console.step4_create_cloud_run(page, project_id, authuser, image)
        
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 8) تعبئة الحقول...")
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 9) ✅")
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 10) Create الخدمة...")
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 11) ✅ Create")
        await bot.send_message(chat_id, f"[@DDarkNetConfigs_1] • 12) انتظار رابط النشر...")

        final_url = await console.step5_get_deployed_url(page)
        domain = extract_domain_from_service_url(final_url)

        await bot.send_message(chat_id, f"🎉 **تم النشر!**\n\n🔗 **الرابط:**\n`{final_url}`")

        return {
            "project_id": project_id,
            "authuser": authuser,
            "final_url": final_url,
            "domain": domain,
        }

    except Exception as e:
        # تصوير الشاشة عند حدوث خطأ
        try:
            screenshot_bytes = await page.screenshot(full_page=True)
            await bot.send_photo(
                chat_id=chat_id, 
                photo=InputFile(io.BytesIO(screenshot_bytes), filename="error.png"),
                caption=f"❌ حدث خطأ:\n`{str(e)[:400]}`",
                parse_mode="Markdown"
            )
        except:
            pass
        raise e
    finally:
        await page.close()
