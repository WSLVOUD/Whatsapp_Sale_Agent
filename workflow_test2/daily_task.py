
import time
from datetime import datetime
from dbmysql.mail_manage import call_webhook



# 判断当前时间是否在禁止时间段内（23:30 ~ 次日 08:00）
# 判断当前时间是否在禁止时间段内（23:30 ~ 次日 08:00）
def is_skip_time():
    now = datetime.now()
    current_hour = now.hour
    current_minute = now.minute

    # 23:30 之后
    if current_hour == 23 and current_minute >= 30:
        return True
    # 0 点到 8 点之前
    if current_hour < 8:
        return True
    return False

# 定时循环执行
def run_scheduler():
    print("🚀 定时任务已启动，每30分钟触发一次 Webhook")
    print("⏰ 禁止执行时间：每天 23:30 ~ 次日 08:00")
    while True:
        # 不在禁止时间才执行
        if not is_skip_time():
            print(f"\n⏳ 当前时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}，开始执行任务...")
            call_webhook()
        else:
            print(f"\n😴 当前时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}，属于禁止执行时段，跳过...")
        
        # 等待 30 分钟（1800秒）
        print(f"⏱️  等待 30 分钟后执行下一次...\n")
        time.sleep(1800)

# 启动任务
if __name__ == "__main__":
    run_scheduler()