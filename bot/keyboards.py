# bot/keyboards.py
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

def main_menu(is_admin=False):
    rows = [
        [InlineKeyboardButton("🚀 نشر خدمة (3 نقاط)", callback_data="deploy")],
        [InlineKeyboardButton("🖼️ تغيير الحاوية", callback_data="set_image")],
        [InlineKeyboardButton("📊 نقاطي", callback_data="my_points")],
        [InlineKeyboardButton("👥 دعوة صديق (3 نقاط)", callback_data="invite")],
        [InlineKeyboardButton("📢 القنوات (نقاط مجانية)", callback_data="channels")],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton("⚙️ لوحة الإدارة", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def admin_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة قناة", callback_data="admin_add_channel")],
        [InlineKeyboardButton("➕ إضافة نقاط لمستخدم", callback_data="admin_add_points")],
        [InlineKeyboardButton("🚫 حظر مستخدم", callback_data="admin_ban")],
        [InlineKeyboardButton("📢 رسالة جماعية", callback_data="admin_broadcast")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="back_main")],
    ])
