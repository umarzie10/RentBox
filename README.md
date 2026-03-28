# Telegram Bot

Bu loyiha rasmda berilgan T/Z asosida tayyorlangan Telegram bot.

## Imkoniyatlar

- `Ro'yxatdan o'tish`: telefon raqam va F.I.Sh saqlanadi
- `E'lon berish`: product name, info, rent, price, holati, owner info
- `Buyurtma berish`: mahsulot qidirish, tanlash, karta ko'rsatish, chek qabul qilish
- `Subscription`: ta'rif tanlash, karta, chek yuborish
- `Bot haqida`: bot bo'yicha qisqa ma'lumot
- `Usta topish`: UstaZone havolasi
- `Role tanlash`: admin yoki foydalanuvchi rejimi
- `E'lonlarim`: foydalanuvchi yaratgan e'lonlar
- `Buyurtmalarim`: foydalanuvchining yuborgan buyurtmalari
- `Admin`: userlar ro'yxati va buyurtmalarni ko'rish

## Ishga tushirish

1. Virtual muhitni yoqing.
2. Kutubxonalarni o'rnating:

```powershell
pip install -r requirements.txt
```

3. `.env.example` nusxasidan `.env` yarating va `BOT_TOKEN`, `BOT_USERNAME`, `ADMIN_IDS` ni to'ldiring.
4. Botni ishga tushiring:

```powershell
python script.py
```

## Eslatma

- Ma'lumotlar `bot.db` ichida `sqlite` formatida saqlanadi.
- Admin panelga faqat `.env` ichidagi `ADMIN_IDS` ga kiritilgan Telegram ID lar kiradi.
- `STICKER_*` maydonlari ixtiyoriy: ular bo'sh bo'lsa bot emoji yuboradi, to'ldirilsa real Telegram sticker yuboradi.
- Agar `aiogram` sizdagi Python `3.14` bilan o'rnatilmasa, Python `3.12` yoki `3.13` virtual muhit tavsiya qilinadi.
