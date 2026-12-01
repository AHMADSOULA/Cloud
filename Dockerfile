# استخدام صورة Playwright الرسمية (تحتوي على كل مكتبات النظام)
FROM mcr.microsoft.com/playwright:v1.48.0-noble

WORKDIR /app

# نسخ وتثبيت مكتبات بايثون
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# نسخ باقي ملفات البوت
COPY . .

# تشغيل البوت
CMD ["python", "main.py"]
