import os, sqlite3, logging
from datetime import datetime
from zoneinfo import ZoneInfo
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

TZ = ZoneInfo(os.getenv('TZ', 'Asia/Chita'))
OWNER = int(os.getenv('OWNER_ID', '0'))
DB = sqlite3.connect(os.getenv('DB_PATH', 'clubtask.sqlite3'))
DB.execute('CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, chat INTEGER, topic INTEGER, at TEXT, body TEXT, sent TEXT DEFAULT "")')
DB.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, chat INTEGER, message INTEGER, body TEXT, sent TEXT, answer TEXT, who TEXT, uid INTEGER, answered TEXT)')
DB.execute('CREATE TABLE IF NOT EXISTS destination(singleton INTEGER PRIMARY KEY CHECK(singleton=1), chat INTEGER, topic INTEGER)')
DB.commit()

def private_owner(u): return owner(u) and u.effective_chat.type == 'private'
def destination(): return DB.execute('SELECT chat,topic FROM destination WHERE singleton=1').fetchone()

async def bind(u,c):
    if not owner(u): return
    m=u.effective_message
    if u.effective_chat.type != 'supergroup' or not m.is_topic_message:
        return await m.reply_text('Вызовите /bind в нужной теме группы.')
    DB.execute('INSERT OR REPLACE INTO destination VALUES(1,?,?)',(m.chat_id,m.message_thread_id))
    DB.execute('UPDATE tasks SET chat=?,topic=?',(m.chat_id,m.message_thread_id))
    DB.commit()
    await m.reply_text('Тема привязана. Управление — в личном чате с ботом.')

async def edit(u,c):
    if not private_owner(u): return
    try:
        n=int(c.args[0]); at=c.args[1]; datetime.strptime(at,'%H:%M'); assert len(at)==5
        body=' '.join(c.args[2:]); assert 0<len(body)<=3000
    except (ValueError,IndexError,AssertionError): return await u.effective_message.reply_text('/edit ID 18:00 Текст задания')
    cur=DB.execute('UPDATE tasks SET at=?,body=? WHERE id=?',(at,body,n)); DB.commit()
    await u.effective_message.reply_text('Задание изменено.' if cur.rowcount else 'Задание не найдено.')

def now(): return datetime.now(TZ)
def stamp(): return now().strftime('%d.%m.%Y %H:%M:%S')
def owner(u): return u.effective_user and u.effective_user.id == OWNER

async def start(u, c):
    if u.effective_chat.type != 'private': return
    await u.effective_message.reply_text('ClubTask работает. /id — ваш ID. /help — команды владельца.')
async def ident(u,c):
    if u.effective_chat.type != 'private': return
    await u.effective_message.reply_text(f'Ваш ID: {u.effective_user.id}')
async def help_cmd(u,c):
    if private_owner(u):
        await u.effective_message.reply_text('ClubTask v1.1\n/bind — один раз в нужной теме группы\n/add 18:00 Проверить чистоту\n/list — расписание\n/edit ID 18:00 Новый текст\n/del ID — удалить задание\n/test — тест в привязанной теме\n/history — последние ответы')
async def add(u,c):
    if not private_owner(u): return
    m=u.effective_message
    dest=destination()
    if not dest: return await m.reply_text('Сначала отправьте /bind в нужной теме группы.')
    try:
        at=c.args[0]; datetime.strptime(at,'%H:%M'); assert len(at)==5
        body=' '.join(c.args[1:]); assert 0<len(body)<=3000
    except (ValueError,IndexError,AssertionError): return await m.reply_text('Формат: /add 18:00 Проверить чистоту')
    cur=DB.execute('INSERT INTO tasks(chat,topic,at,body) VALUES(?,?,?,?)',(*dest,at,body)); DB.commit()
    await m.reply_text(f'Задание #{cur.lastrowid} добавлено. Ежедневно в {at} (Чита).')
async def listing(u,c):
    if not private_owner(u): return
    rows=DB.execute('SELECT id,at,body FROM tasks ORDER BY at').fetchall()
    for i in range(0,len(rows),1):
        n,t,b=rows[i]; await u.effective_message.reply_text(f'#{n} | {t} | {b}')
    if not rows: await u.effective_message.reply_text('Расписание пустое.')
async def delete(u,c):
    if not private_owner(u): return
    try: n=int(c.args[0])
    except (ValueError,IndexError): return await u.effective_message.reply_text('/del ID')
    DB.execute('DELETE FROM tasks WHERE id=?',(n,)); DB.commit(); await u.effective_message.reply_text('Удалено из расписания.')
async def send(bot,chat,topic,body):
    sent=stamp(); cur=DB.execute('INSERT INTO events(chat,body,sent) VALUES(?,?,?)',(chat,body,sent)); eid=cur.lastrowid; DB.commit()
    kb=InlineKeyboardMarkup([[InlineKeyboardButton('✅ Выполнено',callback_data=f'y:{eid}'),InlineKeyboardButton('❌ Не выполнено',callback_data=f'n:{eid}')]])
    msg=await bot.send_message(chat_id=chat,message_thread_id=topic,text=f'📋 {body}\n\nОтправлено: {sent} (Чита)',reply_markup=kb)
    DB.execute('UPDATE events SET message=? WHERE id=?',(msg.message_id,eid)); DB.commit()
async def test(u,c):
    if not private_owner(u): return
    dest=destination()
    if not dest: return await u.effective_message.reply_text('Сначала /bind в нужной теме группы.')
    await send(c.bot,*dest,'Тестовое задание')
    await u.effective_message.reply_text('Тест отправлен.')
async def tick(c):
    if not destination(): return
    t=now(); day=t.date().isoformat(); at=t.strftime('%H:%M')
    for n,chat,topic,body in DB.execute('SELECT id,chat,topic,body FROM tasks WHERE at=? AND sent<>?',(at,day)).fetchall():
        try:
            await send(c.bot,chat,topic,body)
            DB.execute('UPDATE tasks SET sent=? WHERE id=?',(day,n)); DB.commit()
        except Exception: logging.warning('Ошибка отправки задания %s',n)
async def answer(u,c):
    q=u.callback_query; action,eid=q.data.split(':'); eid=int(eid)
    row=DB.execute('SELECT chat,message,body,sent,answer FROM events WHERE id=?',(eid,)).fetchone()
    if not row or not q.message or row[:2]!=(q.message.chat_id,q.message.message_id): return await q.answer('Задание не найдено')
    if row[4]: return await q.answer('Ответ уже записан')
    person=q.from_user; who=person.full_name+(f' (@{person.username})' if person.username else ''); when=stamp(); status='✅ Выполнено' if action=='y' else '❌ Не выполнено'
    DB.execute('UPDATE events SET answer=?,who=?,uid=?,answered=? WHERE id=?',(status,who,person.id,when,eid)); DB.commit()
    await q.answer('Ответ сохранён')
    await q.edit_message_text(f'📋 {row[2]}\n\nОтправлено: {row[3]} (Чита)\n{status}\nОтветил: {who}\nВремя нажатия: {when} (Чита)')
async def history(u,c):
    if not owner(u) or u.effective_chat.type!='private': return
    rows=DB.execute('SELECT body,answer,who,answered FROM events WHERE answer IS NOT NULL ORDER BY id DESC LIMIT 10').fetchall()
    for b,a,w,t in rows: await u.effective_message.reply_text(f'{b}\n{a}\n{w}\n{t}')
    if not rows: await u.effective_message.reply_text('Ответов пока нет.')
def main():
    token=os.getenv('BOT_TOKEN') or os.getenv('TOKEN')
    if not token: raise RuntimeError('Set BOT_TOKEN in hosting environment')
    app=Application.builder().token(token).build()
    for name,fn in [('bind',bind),('edit',edit),('start',start),('id',ident),('help',help_cmd),('add',add),('list',listing),('del',delete),('test',test),('history',history)]: app.add_handler(CommandHandler(name,fn))
    app.add_handler(CallbackQueryHandler(answer,pattern=r'^[yn]:\d+$'))
    app.job_queue.run_repeating(tick,interval=10,first=1)
    app.run_polling()
if __name__=='__main__': main()
