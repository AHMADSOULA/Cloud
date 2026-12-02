# automation/sso_flow.py
import re
import asyncio
import os
from urllib.parse import urlparse, parse_qs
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

def extract_authuser(page_url: str) -> str:
    try:
        qs = parse_qs(urlparse(page_url).query)
        return qs.get('authuser', ['1'])[0]
    except Exception:
        return '1'

async def run_sso_flow(context, sso_url: str, image: str, sender=None, user_tag="@user") -> dict:
    project_id = extract_project_id(sso_url)
    if not project_id:
        raise RuntimeError("❌ Project ID ماكانش في الرابط.")

    log.info(f"🚀 SSO — project={project_id}")
    console = CloudConsole(context, sender=None, user_tag=user_tag)

    page = await context.new_page()

    try:
        # 1. فتح الرابط
        if sender:
            try: await sender.edit_text("⏳𝙡𝙚𝙩 𝙢𝙚 𝙨𝙚𝙚 𝙬𝙝𝙖𝙩 𝙄 𝙘𝙖𝙣 𝙙𝙤...")
            except: pass
            
        await page.goto(sso_url, wait_until="domcontentloaded", timeout=60000)

        if sender:
            try: await sender.edit_text("🔄 𝙎𝙩𝙚𝙥 𝙤𝙣𝙚...")
            except: pass
            
        await console.step1_welcome_screen(page)

        if sender:
            try: await sender.edit_text("⏳𝙩𝙖𝙠𝙞𝙣𝙜 𝙖 𝙘𝙞𝙜𝙖𝙧𝙚𝙩𝙩𝙚 𝙛𝙞𝙧𝙨𝙩...")
            except: pass
            
        # انتظار الداشبورد (هنا سيتوقف إذا كان يحتاج باسوورد)
        await page.wait_for_url("**/home/dashboard**", timeout=45000)
        
        current_qs = parse_qs(urlparse(page.url).query)
        authuser = current_qs.get('authuser', ['1'])[0]

        if sender:
            try: await sender.edit_text("🔄𝙉𝙤𝙬 𝙨𝙩𝙚𝙥 𝙩𝙬𝙤...")
            except: pass
            
        await console.step2_tos_and_country(page)

        if sender:
            try: await sender.edit_text("🔄 𝙎𝙩𝙚𝙥 𝙩𝙝𝙧𝙚𝙚 𝙖𝙨 𝙛𝙖𝙨𝙩 𝙖𝙨 𝙄 𝙘𝙖𝙣 𝙗𝙧𝙤 ...")
            except: pass
            
        await console.step3_enable_api(page, project_id, authuser)

        if sender:
            try: await sender.edit_text("🔄 𝙣𝙤𝙬 𝙩𝙝𝙚 𝙧𝙚𝙖𝙡 𝙟𝙤𝙗: 𝙎𝙩𝙚𝙥 𝙛𝙤𝙪𝙧...")
            except: pass
            
        await console.step4_create_cloud_run(page, project_id, authuser, image)

        if sender:
            try: await sender.edit_text("⏳𝙬𝙖𝙞𝙩, 𝙟𝙪𝙨𝙩 𝙤𝙣𝙚 𝙘𝙞𝙜𝙖𝙧𝙚𝙩𝙩𝙚...")
            except: pass
            
        final_url = await console.step5_get_deployed_url(page)        
        domain = extract_domain_from_service_url(final_url)

        return {
            "success": True,
            "final_url": final_url,
            "domain": domain,
        }

    except Exception as e:
        # 🔴 في حالة حدوث أي خطأ، نأخذ صورة ونتوقف فوراً ونرجع الخطأ
        log.error(f"❌ فشل التنفيذ: {e}")
        screenshot_path = f"/tmp/error_{int(asyncio.get_event_loop().time())}.png"
        try:
            await page.screenshot(path=screenshot_path, full_page=True)
        except:
            pass
            
        return {
            "success": False,
            "error_msg": str(e),
            "screenshot": screenshot_path
        }
    finally:
        try: await page.close()
        except: pass
