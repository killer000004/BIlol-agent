# Bilol AI ni 24/7 Bulutli Serverga (Railway / VPS) Joylash

## 1-qadam: Supabase'da 2 ta jadval yaratish
1. Supabase loyihangizdagi **SQL Editor** ga kiring.
2. `supabase_tables.sql` fayli ichidagi kodni nusxalab tashlang va **Run** bosing (`agent_daily_messages` va `agent_boss_tasks` jadvallari yaratiladi).

## 2-qadam: Railway (yoki VPS) ga joylash
1. Kompyuteringizdagi tayyor **`shaxsiy_akkaunt.session`** va **`.env`** fayllarini ushbu papkaga ko'chiring (shunda serverda qayta Telegram kod kiritish shart bo'lmaydi).
2. **Railway.app** da *New Project → Deploy from GitHub repo* (yoki *Docker*) qiling va `.env` dagi barcha o'zgaruvchilarni **Variables** ga kiriting.
3. Railway bergan doimiy `https://...up.railway.app/ask` manzilini Android telefoningizdagi `Bilol AI` ilovasiga kiriting!

Endi kompyuteringizni o'chirsangiz ham Bilol AI 24/7 ishlayveradi!
