# bot/keyboards.py
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

def main_menu(is_admin=False):
    rows = [
        [InlineKeyboardButton("🚀 نشر خدمة", callback_data="deploy")],
        [InlineKeyboardButton("🖼️ تغيير الحاوية", callback_data="set_image")],
        [InlineKeyboardButton("📊 نقاطي", callback_data="my_points")],
        [InlineKeyboardButton("👥 دعوة صديق", callback_data="invite")],
        [InlineKeyboardButton("📢 قنواتنا (نقاط مجانية)", callback_data="channels")],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton("⚙️ لوحة الإدارة", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def admin_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة قناة", callback_data="admin_add_channel")],
        [InlineKeyboardButton("📢 رسالة جماعية", callback_data="admin_broadcast")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="back_main")],
    ])

def channels_menu(channels, bot_username):
    """بناء قائمة أزرار القنوات"""
    rows = []
    for ch in channels:
        # زر للاشتراك في القناة
        ch_name = ch['channel_username'].replace('@', '')
        rows.append([InlineKeyboardButton(f"اشترك في @{ch_name}", url=f"https://t.me/{ch_name}")])
        # زر للتحقق (يمرر الـ ID)
        rows.append([InlineKeyboardButton("✅ تحققت من الاشتراك", callback_data=f"check_sub:{ch['id']}")])
    
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data="back_main")])
    return InlineKeyboardMarkup(rows)
